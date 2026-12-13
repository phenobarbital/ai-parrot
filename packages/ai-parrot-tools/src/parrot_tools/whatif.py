"""
What-If Scenario Analysis Tool for AI-Parrot
Supports derived metrics, constraints, and optimization
"""
from typing import Dict, List, Mapping, Optional, Set, Tuple, Type, Any, Annotated, Literal
from itertools import combinations, product
from dataclasses import dataclass, field
from enum import Enum
import ast
import hashlib
import json
import logging
import math
import operator
import re
import time
import traceback
import uuid
import warnings
from pydantic import BaseModel, ConfigDict, Field, BeforeValidator, ValidationError, model_validator
import pandas as pd
import numpy as np
from .abstract import AbstractTool, ToolResult
from parrot.outputs.a2ui.recipes.transformers import RegisteredTransformer
from parrot_tools.whatif_models import (
    ConstraintEvaluation,
    DecisionVariable,
    ExecutionLimits,
    MetricDefinition,
    MetricDelta,
    TransformProvenance,
    PythonTransformRef,
    RowFilter,
    ScenarioAction,
    ScenarioDefinition,
    ScenarioSummary,
    TransformParameterDomain,
)
from parrot_tools.whatif_temporal import project_scenario

logger = logging.getLogger(__name__)

# ===== Enums =====

class ObjectiveType(Enum):
    """Type of optimization objective"""
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"
    TARGET = "target"


class ConstraintType(Enum):
    """Type of constraint"""
    MAX_CHANGE = "max_change"  # Don't change more than X%
    MIN_VALUE = "min_value"    # Keep above X
    MAX_VALUE = "max_value"    # Keep below X
    RATIO = "ratio"            # Keep ratio between metrics


# ===== Core Data Classes =====

@dataclass
class Objective:
    """Defines an optimization objective"""
    metric: str
    type: ObjectiveType
    target_value: Optional[float] = None
    weight: float = 1.0
    #: Positive normalization scale; ``None`` means ``max(abs(baseline), 1)``.
    scale: Optional[float] = None

    def __post_init__(self) -> None:
        """Validate the weight and the optional normalization scale."""
        if not (isinstance(self.weight, (int, float)) and math.isfinite(self.weight) and self.weight > 0):
            raise ValueError("INVALID_ACTION: objective weight must be a positive finite number")
        if self.scale is not None and not (math.isfinite(self.scale) and self.scale > 0):
            raise ValueError("INVALID_ACTION: objective scale must be a positive finite number")


@dataclass
class Constraint:
    """Defines a constraint"""
    metric: str
    type: ConstraintType
    value: float
    reference_metric: Optional[str] = None  # For ratio constraints
    scope: Literal["overall", "per_period"] = "overall"


@dataclass
class Action:
    """Defines a possible action"""
    name: str
    column: str
    operation: str  # 'exclude', 'scale', 'set', 'scale_proportional', 'scale_group', 'scale_proportional_group', 'scale_by_value'
    value: any
    cost: float = 0.0
    affects_derived: bool = False
    # Actions sharing a group are mutually exclusive ALTERNATIVES, not steps
    # that stack. `can_adjust_metric('expenses', -30, 0)` offers ten candidate
    # percentages for one decision; applying several of them would compound
    # past the declared bound (-30% then -27% is -48.7%, not -30%). Solvers
    # therefore pick at most one action per group. Left None for genuinely
    # independent actions such as excluding two different regions.
    alternative_group: Optional[str] = None


def _percentage_steps(
    min_pct: float,
    max_pct: float,
    steps: int = 10
) -> List[float]:
    """Return the distinct, non-zero percentage candidates in a range.

    ``np.linspace(15, 15, 10)`` yields the same value ten times, which used to
    become ten identical actions; a solver allowed to take five of them applied
    a "+15%" change as 1.15^5. Collapsing duplicates keeps a fixed percentage
    exactly one action, which is what a single-change what-if question means.

    Args:
        min_pct: Lower bound of the range, as a percentage.
        max_pct: Upper bound of the range, as a percentage.
        steps: How many candidates to spread across a non-degenerate range.

    Returns:
        The candidate percentages, in order, without duplicates or zero
        (a 0% change is a no-op, never a useful action).
    """
    if min_pct == max_pct:
        candidates = [float(min_pct)]
    else:
        candidates = [float(pct) for pct in np.linspace(min_pct, max_pct, steps)]

    seen = set()
    result = []
    for pct in candidates:
        if pct == 0:
            continue
        # Guard against float noise producing near-identical duplicates.
        key = round(pct, 6)
        if key in seen:
            continue
        seen.add(key)
        result.append(pct)
    return result


@dataclass
class ScenarioResult:
    """Internal result with current/projection frames, actions and a cached summary."""
    scenario_name: str
    base_df: pd.DataFrame
    result_df: pd.DataFrame
    actions: List[Action]
    optimizer: 'ScenarioOptimizer'
    calculator: 'MetricsCalculator'
    projection_df: Optional[pd.DataFrame] = None
    summary_cache: Optional[ScenarioSummary] = None
    _metrics_cache: Optional[Dict[str, Dict]] = None
    decision_values: Dict[str, Any] = field(default_factory=dict)

    def compare(self) -> Dict:
        """Return the legacy comparison shape plus status from the cached evaluation.

        The metrics mapping is computed once (by the solver, from the same
        evaluation used for objectives and constraints) and cached on the
        result; repeated calls (table, verdict, visualization) never trigger
        another calculation. A result without a feasible candidate has no
        frame and therefore no metrics.
        """
        metrics = self._metrics_cache
        if metrics is None:
            if self.result_df is None:
                metrics = {}
            else:
                metrics = self.optimizer.evaluate_scenario(self.result_df)
            self._metrics_cache = metrics

        comparison = {
            'scenario_name': self.scenario_name,
            'actions_taken': [
                {
                    'action': action.name,
                    'description': f"{action.operation} {action.column} = {action.value}"
                }
                for action in self.actions
            ],
            'metrics': metrics,
            'summary': {
                'total_actions': len(self.actions),
                'total_cost': sum(a.cost for a in self.actions)
            }
        }
        if self.summary_cache is not None:
            comparison["status"] = {
                "execution_status": self.summary_cache.execution_status,
                "feasible": self.summary_cache.feasible,
                "search_complete": self.summary_cache.search_complete,
                "optimal": self.summary_cache.optimal,
            }
        return comparison

    def visualize(self) -> str:
        """Generate visual summary of the scenario"""
        comparison = self.compare()

        output = [f"\n{'='*70}"]
        output.append(f"Scenario: {self.scenario_name}")
        output.append(f"{'='*70}\n")

        output.append("Actions Taken:")
        if self.actions:
            for i, action_info in enumerate(comparison['actions_taken'], 1):
                output.append(f"  {i}. {action_info['description']}")
        else:
            output.append("  No actions needed - current state meets objectives")

        output.append("\nMetric Changes:")
        output.append(f"{'Metric':<20} {'Baseline':>15} {'Scenario':>15} {'Change':>15} {'% Change':>12}")
        output.append("-" * 80)

        for metric, data in comparison['metrics'].items():
            base_value = data['value'] - data['change']
            output.append(
                f"{metric:<20} {base_value:>15.2f} "
                f"{data['value']:>15.2f} {data['change']:>15.2f} "
                f"{data['pct_change']:>11.2f}%"
            )

        # Add derived metrics info if any
        derived_metrics = [
            m for m in comparison['metrics'].keys() if m in self.calculator.formulas
        ]
        if derived_metrics:
            output.append(f"\nDerived Metrics: {', '.join(derived_metrics)}")

        return "\n".join(output)


# ===== Pydantic Schemas for Tool Input =====

class DerivedMetric(BaseModel):
    """Calculated/derived metric"""
    name: str = Field(description="Name of derived metric (e.g., 'revenue_per_visit')")
    formula: str = Field(description="Formula as string (e.g., 'revenue / visits')")
    description: Optional[str] = Field(None, description="Description of what it represents")


class WhatIfObjective(BaseModel):
    """Objective for scenario optimization"""
    type: str = Field(description="Type: minimize, maximize, or target")
    metric: str = Field(description="Column/metric name (can be derived)")
    target_value: Optional[float] = None
    weight: float = 1.0


class WhatIfConstraint(BaseModel):
    """Constraint for scenario"""
    type: str = Field(description="Type: max_change, min_value, max_value, or ratio")
    metric: str
    value: float
    reference_metric: Optional[str] = None
    scope: Literal["overall", "per_period"] = "overall"


def validate_dict_or_json(v: Any) -> Dict:
    """Validate that value is a dict, or parse it from JSON string"""
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return {}
    return {}


class WhatIfAction(BaseModel):
    """Possible action to take.

    Preserve type/target/parameters; validate and normalize only supported
    operation contracts. Legacy ``type`` names map onto the canonical
    operations of :class:`parrot_tools.whatif_models.ScenarioAction`.
    """
    type: str = Field(description="Type: close_region, exclude_values, adjust_metric, set_value, scale_proportional")
    target: str
    parameters: Annotated[Dict, BeforeValidator(validate_dict_or_json)] = Field(default_factory=dict)

    def to_scenario_action(self) -> ScenarioAction:
        """Return the canonical action or raise a coded validation error
        without applying any mutation.

        Unknown types, unknown parameter keys, malformed JSON and non-finite
        values are rejected here; a partially valid batch never becomes an
        empty or silently defaulted action.
        """
        action_type = (self.type or "").lower()
        params = self.parameters if isinstance(self.parameters, dict) else {}
        try:
            if action_type in ("close_region", "exclude_values"):
                allowed = {"column", "values", "regions"}
                unknown = set(params) - allowed
                if unknown:
                    raise ValueError(f"UNSUPPORTED_PARAMETER: {sorted(unknown)}")
                column = params.get("column", self.target)
                values = params.get("values", params.get("regions"))
                if values is None:
                    values = [self.target]
                if not isinstance(values, list):
                    values = [values]
                where = [RowFilter(column=column, operator="in", value=values)]
                return ScenarioAction(
                    id=f"{action_type}_{column}",
                    operation="remove_rows",
                    where=where,
                )
            if action_type == "adjust_metric":
                allowed = {"min_pct", "max_pct", "group_by", "by_region", "scale", "value"}
                unknown = set(params) - allowed
                if unknown:
                    raise ValueError(f"UNSUPPORTED_PARAMETER: {sorted(unknown)}")
                if "scale" in params or "value" in params:
                    scale = params.get("scale", params.get("value"))
                    return ScenarioAction(
                        id=f"adjust_{self.target}",
                        operation="scale",
                        column=self.target,
                        value=scale,
                    )
                min_pct = params.get("min_pct", -50)
                max_pct = params.get("max_pct", 50)
                if min_pct != max_pct:
                    raise ValueError(
                        "AMBIGUOUS_ACTION: a non-degenerate percentage range "
                        "without an objective or decision cannot be normalized "
                        "to a single action; declare an explicit scale or a decision"
                    )
                return ScenarioAction(
                    id=f"adjust_{self.target}",
                    operation="scale",
                    column=self.target,
                    value=1 + float(min_pct) / 100,
                )
            if action_type == "set_value":
                allowed = {"value"}
                unknown = set(params) - allowed
                if unknown:
                    raise ValueError(f"UNSUPPORTED_PARAMETER: {sorted(unknown)}")
                if "value" not in params:
                    raise ValueError("set_value requires parameters.value")
                return ScenarioAction(
                    id=f"set_{self.target}",
                    operation="set_value",
                    column=self.target,
                    value=params["value"],
                )
            if action_type == "scale_proportional":
                allowed = {"min_pct", "max_pct", "affected_columns", "group_by", "by_region", "scale"}
                unknown = set(params) - allowed
                if unknown:
                    raise ValueError(f"UNSUPPORTED_PARAMETER: {sorted(unknown)}")
                affected = params.get("affected_columns", [])
                if not affected:
                    raise ValueError("scale_proportional requires affected_columns")
                if "scale" in params:
                    scale = params["scale"]
                else:
                    min_pct = params.get("min_pct", -50)
                    max_pct = params.get("max_pct", 100)
                    if min_pct != max_pct:
                        raise ValueError(
                            "AMBIGUOUS_ACTION: a non-degenerate percentage range "
                            "without an objective or decision cannot be normalized "
                            "to a single action; declare an explicit scale or a decision"
                        )
                    scale = 1 + float(min_pct) / 100
                effects = {col: f"{col}_per_{self.target}" for col in affected}
                return ScenarioAction(
                    id=f"scale_proportional_{self.target}",
                    operation="scale_proportional",
                    column=self.target,
                    value=scale,
                    effects=effects,
                )
            if action_type == "python_transform":
                allowed = {"transformer", "version", "params", "input_alias", "output"}
                unknown = set(params) - allowed
                if unknown:
                    raise ValueError(f"UNSUPPORTED_PARAMETER: {sorted(unknown)}")
                ref = PythonTransformRef(
                    transformer=params.get("transformer", self.target),
                    version=str(params.get("version", "")),
                    params=params.get("params", {}),
                    input_alias=params.get("input_alias", "source"),
                    output=params.get("output", "result"),
                )
                return ScenarioAction(
                    id=f"python_transform_{ref.transformer}",
                    operation="python_transform",
                    python=ref,
                )
            raise ValueError(f"UNKNOWN_OPERATION: '{self.type}'")
        except ValidationError as exc:
            raise ValueError(f"INVALID_ACTION: {exc}") from exc


class WhatIfInput(BaseModel):
    """Input schema for WhatIfTool"""
    scenario_description: str
    df_name: Optional[str] = None
    objectives: List[WhatIfObjective] = Field(default_factory=list)
    constraints: List[WhatIfConstraint] = Field(default_factory=list)
    possible_actions: List[WhatIfAction]
    derived_metrics: List[DerivedMetric] = Field(
        default_factory=list,
        description="Calculated metrics from existing columns"
    )
    max_actions: int = 5
    algorithm: str = "greedy"  # greedy or genetic


# ===== Metrics Calculator =====

# Formula resource limits (spec §2): 4.096 characters, 256 nodes, depth 32.
_FORMULA_MAX_CHARS = 4096
_FORMULA_MAX_NODES = 256
_FORMULA_MAX_DEPTH = 32

# Enumerated vectorized functions; ``np.<name>`` is an exact validated alias.
_FORMULA_FUNCTIONS = {
    "abs": np.abs,
    "minimum": np.minimum,
    "maximum": np.maximum,
    "where": np.where,
    "clip": np.clip,
    "sqrt": np.sqrt,
    "log": np.log,
    "exp": np.exp,
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_CMP_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

# Aggregations that combine two columns instead of reducing one.
_TWO_COLUMN_AGGREGATIONS = {"ratio_of_sums", "weighted_mean"}


def _formula_depth(node: ast.AST, depth: int = 0) -> int:
    """Return the maximum nesting depth of an AST node."""
    children = list(ast.iter_child_nodes(node))
    if not children:
        return depth
    return max(_formula_depth(child, depth + 1) for child in children)


class _FormulaValidator(ast.NodeVisitor):
    """Reject every node outside the restricted formula allowlist."""

    def __init__(self) -> None:
        self.names: Set[str] = set()

    def visit_Expression(self, node: ast.Expression) -> None:
        self.visit(node.body)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if type(node.op) not in _BIN_OPS:
            raise ValueError(f"FORMULA_REJECTED: operator {type(node.op).__name__} is not allowed")
        self.visit(node.left)
        self.visit(node.right)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> None:
        if type(node.op) not in _UNARY_OPS:
            raise ValueError(f"FORMULA_REJECTED: unary {type(node.op).__name__} is not allowed")
        self.visit(node.operand)

    def visit_Compare(self, node: ast.Compare) -> None:
        for op in node.ops:
            if type(op) not in _CMP_OPS:
                raise ValueError(f"FORMULA_REJECTED: comparison {type(op).__name__} is not allowed")
        self.visit(node.left)
        for comparator in node.comparators:
            self.visit(comparator)

    def visit_Name(self, node: ast.Name) -> None:
        self.names.add(node.id)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("FORMULA_REJECTED: only numeric constants are allowed")
        if not math.isfinite(node.value):
            raise ValueError("FORMULA_REJECTED: constants must be finite")

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "np":
            name = func.attr
        else:
            raise ValueError("FORMULA_REJECTED: only enumerated functions are callable")
        if name not in _FORMULA_FUNCTIONS:
            raise ValueError(f"FORMULA_REJECTED: function '{name}' is not allowed")
        if node.keywords:
            raise ValueError("FORMULA_REJECTED: keyword arguments are not allowed")
        for arg in node.args:
            self.visit(arg)

    def generic_visit(self, node: ast.AST) -> None:
        raise ValueError(f"FORMULA_REJECTED: node {type(node).__name__} is not allowed")


class _FormulaEvaluator:
    """Evaluate a validated AST against a column context; never uses eval."""

    def __init__(self, context: Dict[str, Any]):
        self._context = context

    def evaluate(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return self.evaluate(node.body)
        if isinstance(node, ast.BinOp):
            return _BIN_OPS[type(node.op)](self.evaluate(node.left), self.evaluate(node.right))
        if isinstance(node, ast.UnaryOp):
            return _UNARY_OPS[type(node.op)](self.evaluate(node.operand))
        if isinstance(node, ast.Compare):
            left = self.evaluate(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                right = self.evaluate(comparator)
                result = _CMP_OPS[type(op)](left, right)
                left = right
            return result
        if isinstance(node, ast.Name):
            return self._context[node.id]
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr
            args = [self.evaluate(arg) for arg in node.args]
            return _FORMULA_FUNCTIONS[name](*args)
        raise ValueError(f"FORMULA_REJECTED: node {type(node).__name__} is not allowed")


def _parse_formula(formula: str) -> Tuple[ast.Expression, Set[str]]:
    """Parse and validate a formula; return its AST and referenced names.

    Raises a coded ``ValueError`` for oversize expressions, unknown nodes,
    arbitrary calls/attributes and non-finite constants — before any
    evaluation happens.
    """
    if not isinstance(formula, str) or not formula.strip():
        raise ValueError("FORMULA_REJECTED: formula must be a non-empty string")
    if len(formula) > _FORMULA_MAX_CHARS:
        raise ValueError(f"FORMULA_REJECTED: formula exceeds {_FORMULA_MAX_CHARS} characters")
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"FORMULA_REJECTED: invalid syntax: {exc.msg}") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > _FORMULA_MAX_NODES:
        raise ValueError(f"FORMULA_REJECTED: formula exceeds {_FORMULA_MAX_NODES} nodes")
    if _formula_depth(tree) > _FORMULA_MAX_DEPTH:
        raise ValueError(f"FORMULA_REJECTED: formula exceeds depth {_FORMULA_MAX_DEPTH}")
    validator = _FormulaValidator()
    validator.visit(tree)
    return tree, validator.names


class MetricsCalculator:
    """Validate formulas and compute dependency-ordered metrics with declared aggregation."""

    def __init__(self):
        self.formulas: Dict[str, str] = {}
        self.descriptions: Dict[str, str] = {}
        self.definitions: Dict[str, MetricDefinition] = {}
        self._parsed: Dict[str, Tuple[ast.Expression, Set[str]]] = {}
        self._order: Optional[List[str]] = None

    def register_metric(self, name: str, formula: str, description: str = ""):
        """Register a derived metric (legacy entry point, additive ``sum``)."""
        self.formulas[name] = formula
        self.descriptions[name] = description
        self._parsed[name] = _parse_formula(formula)
        self._order = None

    def register_definition(self, definition: MetricDefinition) -> None:
        """Register a validated metric; reject cycles/unknown dependencies when preparing the schema."""
        name = definition.name
        self.definitions[name] = definition
        if definition.formula is not None:
            self.formulas[name] = definition.formula
            self.descriptions[name] = definition.unit or ""
            self._parsed[name] = _parse_formula(definition.formula)
        self._order = None
        # Fail fast: cycles and unknown references are schema errors, not
        # runtime surprises; validate now so nothing mutates later.
        self._topological_order()

    def _topological_order(self) -> List[str]:
        """Return derived metric names in dependency order; reject cycles."""
        if self._order is not None:
            return self._order
        order: List[str] = []
        state: Dict[str, int] = {}  # 0=unvisited, 1=in stack, 2=done

        def visit(name: str, stack: Tuple[str, ...]) -> None:
            mark = state.get(name, 0)
            if mark == 2:
                return
            if mark == 1:
                cycle = " -> ".join(stack + (name,))
                raise ValueError(f"METRIC_CYCLE: dependency cycle detected: {cycle}")
            state[name] = 1
            for dep in self._parsed.get(name, (None, set()))[1]:
                if dep in self._parsed:
                    visit(dep, stack + (name,))
            state[name] = 2
            order.append(name)

        for name in self._parsed:
            visit(name, ())
        self._order = order
        return order

    def _check_columns(self, df: pd.DataFrame) -> None:
        """Reject duplicate column names; they make alignment ambiguous."""
        if df.columns.duplicated().any():
            dupes = sorted({str(c) for c in df.columns[df.columns.duplicated()]})
            raise ValueError(f"DUPLICATE_COLUMN: duplicated column names: {dupes}")

    def _check_nulls(self, df: pd.DataFrame, columns: Set[str]) -> None:
        """Default null policy: error for columns used in formulas."""
        for col in sorted(columns):
            if col in df.columns and df[col].isna().any():
                raise ValueError(f"NULL_VALUES: column '{col}' contains null values")

    def calculate(self, df: pd.DataFrame, metric_name: str) -> pd.Series:
        """Calculate a derived metric through the restricted evaluator."""
        if metric_name not in self.formulas:
            # If not derived, return column directly
            if metric_name in df.columns:
                return df[metric_name]
            raise ValueError(f"Metric '{metric_name}' not found in DataFrame or formulas")

        tree, names = self._parsed[metric_name]
        unknown = {n for n in names if n not in df.columns and n not in self._parsed}
        if unknown:
            raise ValueError(f"UNKNOWN_REFERENCE: metric '{metric_name}' references unknown columns: {sorted(unknown)}")
        self._check_nulls(df, {n for n in names if n in df.columns})

        context = {col: df[col] for col in df.columns}
        # Materialize dependencies first so chained formulas see them.
        for dep in self._topological_order():
            if dep in names and dep not in context:
                context[dep] = self.calculate(df, dep)

        try:
            result = _FormulaEvaluator(context).evaluate(tree)
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(
                f"Error calculating '{metric_name}': {str(e)}"
            ) from e
        return pd.Series(result, index=df.index)

    def add_to_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """Materialize all derived columns in a copy, in topological order.

        Pre-existing derived columns are replaced so published data and
        reported metrics always agree; index alignment is preserved.
        """
        self._check_columns(df)
        df_copy = df.copy()
        for metric_name in self._topological_order():
            df_copy[metric_name] = self.calculate(df_copy, metric_name)
        return df_copy

    def _aggregation_column(self, definition: MetricDefinition, df: pd.DataFrame) -> str:
        """Return the column an aggregation reduces.

        A formula-backed metric reduces its own materialized column. A
        formula-less metric reduces its declared ``numerator``; when no
        numerator is declared and ``name`` is not itself a column, the value
        column must be the single remaining numeric base column that is not
        the weight/denominator — otherwise the declaration is ambiguous and
        rejected with a coded error instead of guessing.
        """
        if definition.aggregation in _TWO_COLUMN_AGGREGATIONS and definition.numerator:
            return definition.numerator
        if definition.formula is not None:
            return definition.name
        if definition.numerator:
            return definition.numerator
        if definition.name in df.columns:
            return definition.name
        excluded = {definition.weight_column, definition.denominator} - {None}
        candidates = [
            col
            for col in df.columns
            if col not in excluded
            and col not in self.definitions
            and col not in self.formulas
            and (pd.api.types.is_numeric_dtype(df[col]) or bool(df[col].isna().all()))
        ]
        if len(candidates) == 1:
            return candidates[0]
        # Null policy is checked before rejecting an ambiguous declaration so a
        # dataframe that already violates it fails with the coded null error.
        if definition.null_policy == "error":
            for col in candidates:
                if df[col].isna().any():
                    raise ValueError(f"NULL_VALUES: column '{col}' contains null values")
        raise ValueError(
            f"MISSING_AGGREGATION: metric '{definition.name}' has no formula and no declared "
            "numerator; declare numerator (the value column the aggregation reduces) so the "
            "aggregation is explicit"
        )

    def aggregate(self, df: pd.DataFrame, metric_name: str) -> Optional[float]:
        """Aggregate a materialized metric according to its definition.

        A metric with division (ratio) is never summed by inference: it
        requires an explicit aggregation declaration. Returns ``None`` when
        the value is undefined (all values skipped, zero denominator).
        """
        definition = self.definitions.get(metric_name)
        if definition is None:
            if metric_name in self.formulas:
                raise ValueError(
                    f"MISSING_AGGREGATION: metric '{metric_name}' has no declared aggregation; "
                    "register it with register_definition and an explicit aggregation "
                    "(e.g. ratio_of_sums with numerator/denominator) instead of summing a ratio"
                )
            if metric_name in df.columns:
                series = df[metric_name]
                if series.isna().any():
                    raise ValueError(f"NULL_VALUES: column '{metric_name}' contains null values")
                return float(series.sum())
            raise ValueError(f"Metric '{metric_name}' not found in DataFrame or formulas")

        materialized = self.add_to_dataframe(df)
        column = self._aggregation_column(definition, df)
        if column not in materialized.columns:
            raise ValueError(f"UNKNOWN_REFERENCE: aggregation column '{column}' not materialized")
        series = materialized[column]
        if not isinstance(series, pd.Series):
            series = pd.Series(series, index=materialized.index)
        if definition.formula is None and column in df.columns:
            # Aggregate the raw base column so null policy applies to source values.
            series = df[column]

        omitted = 0
        if definition.null_policy == "skip":
            omitted = int(series.isna().sum())
            series = series.dropna()
            if series.empty:
                return None  # all nulls -> undefined
        elif series.isna().any():
            raise ValueError(f"NULL_VALUES: column '{column}' contains null values")

        agg = definition.aggregation
        if agg == "sum":
            return float(series.sum())
        if agg == "mean":
            return float(series.mean())
        if agg == "count":
            return float(len(series))
        if agg == "nunique":
            return float(series.nunique())
        if agg == "last":
            return float(series.iloc[-1])
        if agg == "weighted_mean":
            weights = materialized[definition.weight_column]
            if definition.null_policy == "skip":
                weights = weights.loc[series.index]
            if weights.isna().any():
                raise ValueError(f"NULL_VALUES: weight column '{definition.weight_column}' contains null values")
            total_weight = float(weights.sum())
            if total_weight == 0:
                return None  # zero total weight -> undefined
            return float((series * weights).sum() / total_weight)
        if agg == "ratio_of_sums":
            denominator = materialized[definition.denominator]
            if definition.null_policy == "skip":
                denominator = denominator.loc[series.index]
            if denominator.isna().any():
                raise ValueError(f"NULL_VALUES: denominator column '{definition.denominator}' contains null values")
            denom_sum = float(denominator.sum())
            if denom_sum == 0:
                return None  # zero denominator -> undefined, never NaN/Inf
            return float(series.sum() / denom_sum)
        raise ValueError(f"MISSING_AGGREGATION: unsupported aggregation '{agg}'")

    def get_base_value(self, df: pd.DataFrame, metric_name: str) -> float:
        """Legacy entry point over the same evaluator; undefined values raise a coded ValueError."""
        if metric_name in self.definitions:
            value = self.aggregate(df, metric_name)
            if value is None:
                raise ValueError(f"UNDEFINED_METRIC: metric '{metric_name}' is undefined")
            return value
        if metric_name in df.columns and metric_name not in self.formulas:
            series = df[metric_name]
            if series.isna().any():
                raise ValueError(f"NULL_VALUES: column '{metric_name}' contains null values")
            return float(series.sum())
        series = self.calculate(df, metric_name)
        if series.isna().any():
            raise ValueError(f"NULL_VALUES: metric '{metric_name}' produced null values")
        return float(series.sum())


# ===== Scenario Optimizer =====

class ScenarioOptimizer:
    """Optimizer with support for derived metrics"""

    def __init__(self, base_df: pd.DataFrame, calculator: MetricsCalculator):
        self.base_df = base_df.copy()
        self.calculator = calculator
        #: Number of candidate materializations performed (shared evaluations).
        self.evaluations = 0
        #: Normalization scales applied by default (visible assumption).
        self.default_scales: Dict[str, float] = {}

        # Calculate base metrics (including derived)
        self.base_with_derived = calculator.add_to_dataframe(base_df)
        self.base_metrics = {}

        for col in self.base_with_derived.columns:
            if pd.api.types.is_numeric_dtype(self.base_with_derived[col]):
                self.base_metrics[col] = {
                    'sum': self.base_with_derived[col].sum(),
                    'mean': self.base_with_derived[col].mean(),
                }
        # Baseline values through the same declared aggregations.
        self.base_values: Dict[str, Optional[float]] = {}
        for col in self.base_with_derived.columns:
            if not pd.api.types.is_numeric_dtype(self.base_with_derived[col]):
                continue
            if col in calculator.definitions or col in calculator.formulas:
                try:
                    self.base_values[col] = calculator.aggregate(self.base_df, col)
                except ValueError:
                    self.base_values[col] = self.base_metrics[col]["sum"]
            else:
                self.base_values[col] = self.base_metrics[col]["sum"]

    def evaluate_scenario(self, df: pd.DataFrame) -> Dict[str, Dict]:
        """Evaluate metrics of a scenario (including derived).

        Values come from the declared aggregation of each metric; pct_change
        follows the spec policy: ``(scenario - baseline) / abs(baseline) * 100``,
        zero baseline with zero change -> 0, zero baseline with non-zero change
        -> ``None`` (``ZERO_BASELINE``). NaN/Inf are never emitted.
        """
        self.evaluations += 1
        # Add derived metrics
        df_with_derived = self.calculator.add_to_dataframe(df)

        scenario_metrics = {}
        for col in df_with_derived.columns:
            if not pd.api.types.is_numeric_dtype(df_with_derived[col]):
                continue
            if col in self.calculator.definitions or col in self.calculator.formulas:
                try:
                    scenario_value: Optional[float] = self.calculator.aggregate(df, col)
                except ValueError:
                    scenario_value = float(df_with_derived[col].sum())
            else:
                scenario_value = float(df_with_derived[col].sum())

            base_value = self.base_values.get(col, 0)
            if scenario_value is None or base_value is None:
                scenario_metrics[col] = {
                    "value": scenario_value,
                    "change": None,
                    "pct_change": None,
                    "reason": "UNDEFINED_METRIC",
                }
                continue
            change = scenario_value - base_value
            if base_value == 0:
                pct_change: Optional[float] = 0.0 if change == 0 else None
                reason = None if change == 0 else "ZERO_BASELINE"
            else:
                pct_change = change / abs(base_value) * 100
                reason = None
            entry = {
                "value": scenario_value,
                "change": change,
                "pct_change": pct_change,
            }
            if reason:
                entry["reason"] = reason
            scenario_metrics[col] = entry

        return scenario_metrics

    def check_constraints(
        self,
        df: pd.DataFrame,
        constraints: List[Constraint],
        metrics: Optional[Dict[str, Dict]] = None,
    ) -> Tuple[bool, List[str]]:
        """Check if scenario meets constraints.

        An undefined metric/ratio never passes silently: it is reported as a
        violation with its reason. Pass ``metrics`` to reuse an evaluation
        already materialized for the same frame.
        """
        scenario_metrics = metrics if metrics is not None else self.evaluate_scenario(df)
        assessed = self.assess_constraints(scenario_metrics, constraints)
        violations = [message for evaluation, message in assessed if evaluation.status != "satisfied"]
        return len(violations) == 0, violations

    @staticmethod
    def _finite_or_none(value: Any) -> Optional[float]:
        """Return a finite float or ``None`` (JSON models reject NaN/Inf)."""
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    def assess_constraints(
        self,
        metrics: Dict[str, Dict],
        constraints: List[Constraint],
    ) -> List[Tuple[ConstraintEvaluation, str]]:
        """Evaluate every constraint against an already materialized metric map.

        Returns one ``(ConstraintEvaluation, message)`` pair per constraint;
        ``message`` is empty for satisfied constraints.
        """
        out: List[Tuple[ConstraintEvaluation, str]] = []
        for constraint in constraints:
            limit = self._finite_or_none(constraint.value)
            data = metrics.get(constraint.metric)
            if not data or data.get("value") is None:
                out.append(
                    (
                        ConstraintEvaluation(
                            metric=constraint.metric, status="undefined", limit=limit, reason="UNDEFINED_METRIC"
                        ),
                        f"{constraint.metric} is undefined; constraint cannot be verified",
                    )
                )
                continue
            value = data["value"]
            if constraint.type == ConstraintType.MAX_CHANGE:
                pct = data.get("pct_change")
                if pct is None:
                    out.append(
                        (
                            ConstraintEvaluation(
                                metric=constraint.metric,
                                status="undefined",
                                limit=limit,
                                reason=data.get("reason") or "UNDEFINED_METRIC",
                            ),
                            f"{constraint.metric} relative change is undefined ({data.get('reason') or 'UNDEFINED_METRIC'})",
                        )
                    )
                    continue
                violated = abs(pct) > constraint.value
                message = (
                    f"{constraint.metric} changed by {pct:.2f}%, exceeds limit of {constraint.value}%"
                    if violated
                    else ""
                )
                actual = self._finite_or_none(pct)
            elif constraint.type == ConstraintType.MIN_VALUE:
                violated = value < constraint.value
                message = f"{constraint.metric} = {value:.2f}, below minimum of {constraint.value}" if violated else ""
                actual = self._finite_or_none(value)
            elif constraint.type == ConstraintType.MAX_VALUE:
                violated = value > constraint.value
                message = (
                    f"{constraint.metric} = {value:.2f}, exceeds maximum of {constraint.value}" if violated else ""
                )
                actual = self._finite_or_none(value)
            elif constraint.type == ConstraintType.RATIO:
                ref_data = metrics.get(constraint.reference_metric) if constraint.reference_metric else None
                if not ref_data or ref_data.get("value") in (None, 0):
                    out.append(
                        (
                            ConstraintEvaluation(
                                metric=constraint.metric, status="undefined", limit=limit, reason="UNDEFINED_RATIO"
                            ),
                            f"Ratio {constraint.metric}/{constraint.reference_metric} is undefined",
                        )
                    )
                    continue
                ratio = value / ref_data["value"]
                violated = ratio > constraint.value
                message = (
                    f"Ratio {constraint.metric}/{constraint.reference_metric} = {ratio:.2f}, "
                    f"exceeds {constraint.value}"
                    if violated
                    else ""
                )
                actual = self._finite_or_none(ratio)
            else:  # pragma: no cover - enum exhausted
                continue
            out.append(
                (
                    ConstraintEvaluation(
                        metric=constraint.metric,
                        status="violated" if violated else "satisfied",
                        actual=actual,
                        limit=limit,
                    ),
                    message,
                )
            )
        return out

    def objective_scale(self, objective: Objective) -> float:
        """Positive normalization scale of an objective.

        Without an explicit scale, ``max(abs(baseline), 1)`` is used and the
        value is recorded in :attr:`default_scales` as a visible assumption.
        """
        if objective.scale is not None:
            return float(objective.scale)
        baseline = self.base_values.get(objective.metric)
        scale = max(abs(float(baseline)), 1.0) if baseline is not None else 1.0
        self.default_scales[objective.metric] = scale
        return scale

    def objective_function(
        self,
        df: pd.DataFrame,
        objectives: List[Objective],
        metrics: Optional[Dict[str, Dict]] = None,
    ) -> float:
        """Calculate the normalized weighted objective value (higher is better).

        Each contribution is ``weight * direction * (value - baseline) / scale``
        (target objectives use ``-abs(value - target) / scale``); there is no
        implicit action-cost penalty. Pass ``metrics`` to reuse an evaluation.
        """
        scenario_metrics = metrics if metrics is not None else self.evaluate_scenario(df)
        total_score = 0.0

        for obj in objectives:
            metric_data = scenario_metrics.get(obj.metric)
            if not metric_data or metric_data.get("value") is None:
                continue

            value = metric_data['value']
            scale = self.objective_scale(obj)
            baseline = self.base_values.get(obj.metric) or 0.0
            score = 0.0

            if obj.type == ObjectiveType.MINIMIZE:
                score = -(value - baseline) / scale
            elif obj.type == ObjectiveType.MAXIMIZE:
                score = (value - baseline) / scale
            elif obj.type == ObjectiveType.TARGET:
                score = -abs(value - obj.target_value) / scale

            total_score += score * obj.weight

        return total_score

    def evaluate_candidate(
        self,
        df: pd.DataFrame,
        constraints: List[Constraint],
        objectives: List[Objective],
    ) -> Tuple[Dict[str, Dict], List[Tuple[ConstraintEvaluation, str]], float]:
        """Materialize a candidate once; objectives and constraints share it."""
        metrics = self.evaluate_scenario(df)
        assessed = self.assess_constraints(metrics, constraints)
        score = self.objective_function(df, objectives, metrics=metrics)
        return metrics, assessed, score


# ===== Curated Python transformations (host policy, M3) =====

#: Resource limits applied to curated transform output before adoption (§2).
_CURATED_MAX_ROWS = 1_000_000
_CURATED_MAX_BYTES = 268_435_456

#: Operations that change the row set of the working frame.
_ROW_MUTATING_OPERATIONS = frozenset({"insert_rows", "remove_rows"})

#: Canonical operations that write exactly one declared column.
_COLUMN_WRITING_OPERATIONS = frozenset({"scale", "increment", "set_value"})


def _json_stable(value: Any) -> Any:
    """Return a deterministic, JSON-only rendering of a scalar/list/dict value.

    Nested mutable objects (sets, frames, arbitrary objects) are rejected:
    curated params and rows must stay JSON-safe (§2).
    """
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"INVALID_ACTION: non-finite value {value!r} is not JSON-safe")
        return value
    if isinstance(value, (list, tuple)):
        return [_json_stable(item) for item in value]
    if isinstance(value, dict):
        normalized = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("INVALID_ACTION: mapping keys must be strings")
            normalized[key] = _json_stable(item)
        return normalized
    raise ValueError(
        f"INVALID_ACTION: value of type {type(value).__name__} is not JSON-safe; " "nested mutable objects are rejected"
    )


def _scalar_cell(value: Any) -> Any:
    """Return a plain Python scalar for a dataframe cell; reject mutable cells."""
    if isinstance(value, np.generic):
        value = value.item()
    if value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return _json_stable(value)


def _scalarize_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Deep-copy a frame converting every cell to a plain Python scalar.

    The copy handed to a curated function shares no mutable state with the
    working frame, so a function mutating its input cannot corrupt the
    baseline or the batch (§2 output integrity).
    """
    if df.columns.duplicated().any():
        raise ValueError("DUPLICATE_COLUMN: duplicated column names make curated output ambiguous")
    data = {str(column): [_scalar_cell(cell) for cell in df[column].tolist()] for column in df.columns}
    return pd.DataFrame(data, index=df.index.copy())


def _frame_nbytes(df: pd.DataFrame) -> int:
    """Return a conservative byte size for a frame, including object cells."""
    size = int(df.memory_usage(index=True, deep=True).sum())
    for column in df.columns:
        if df[column].dtype == object:
            size += sum(len(str(cell)) for cell in df[column].tolist())
    return size


def _dtype_family(dtype: Any) -> str:
    """Classify a pandas dtype into the declared output dtype families."""
    if pd.api.types.is_bool_dtype(dtype):
        return "bool"
    if pd.api.types.is_integer_dtype(dtype):
        return "int"
    if pd.api.types.is_float_dtype(dtype):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return "datetime"
    return "str"


class CuratedTransformRegistration(BaseModel):
    """Host-only policy wrapping an A2UI :class:`RegisteredTransformer`.

    Validates the host declaration (version, digest, params model, declared
    effects and optimizable domains) and derives a normalized contract digest
    from the params schema, declared columns/dtypes, aliases and domains.

    shortcut: one DataFrame input and one selected DataFrame output per
    transform; upgrade when an authorized multi-input contract with explicit
    per-source snapshots is approved (spec §7 Known Shortcuts).
    """

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True, frozen=True)

    registered: RegisteredTransformer
    version: str
    code_digest: str
    params_model: type[BaseModel]
    writes_columns: frozenset[str] = frozenset()
    output_dtypes: dict[str, str] = Field(default_factory=dict)
    changes_rows: bool = False
    optimizable_params: dict[str, TransformParameterDomain] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_host_policy(self) -> "CuratedTransformRegistration":
        """Validate the host policy and derive the normalized contract digest."""
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("INVALID_TRANSFORM_CONFIG: version must be a non-empty string")
        if not isinstance(self.code_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", self.code_digest):
            raise ValueError("INVALID_TRANSFORM_CONFIG: code_digest must be a SHA-256 hex digest")
        if not (isinstance(self.params_model, type) and issubclass(self.params_model, BaseModel)):
            raise ValueError("INVALID_TRANSFORM_CONFIG: params_model must be a pydantic BaseModel subclass")
        if self.params_model.model_config.get("extra") != "forbid":
            raise ValueError("INVALID_TRANSFORM_CONFIG: params_model must forbid extra keys")
        for column in self.writes_columns:
            if not isinstance(column, str) or not column.strip():
                raise ValueError("INVALID_TRANSFORM_CONFIG: writes_columns must be non-empty strings")
        for column, dtype in self.output_dtypes.items():
            if column not in self.writes_columns:
                raise ValueError(f"INVALID_TRANSFORM_CONFIG: output_dtypes declares '{column}' outside writes_columns")
            if dtype not in {"int", "float", "str", "bool", "datetime"}:
                raise ValueError(
                    f"INVALID_TRANSFORM_CONFIG: output_dtypes['{column}'] must be one of " "int/float/str/bool/datetime"
                )
        for name in self.optimizable_params:
            if name not in self.params_model.model_fields:
                raise ValueError(
                    f"INVALID_TRANSFORM_CONFIG: optimizable param '{name}' is not declared by params_model"
                )
        # Normalized contract digest: params schema, declared columns/dtypes,
        # aliases and domains — never repr(func) or the name alone (§2.8).
        contract = {
            "params_schema": self.params_model.model_json_schema(),
            "writes_columns": sorted(self.writes_columns),
            "output_dtypes": dict(sorted(self.output_dtypes.items())),
            "changes_rows": self.changes_rows,
            "requires_columns": {
                alias: sorted(columns) for alias, columns in sorted(self.registered.manifest.requires_columns.items())
            },
            "optimizable_params": {
                name: domain.model_dump(mode="json") for name, domain in sorted(self.optimizable_params.items())
            },
        }
        digest = hashlib.sha256(
            json.dumps(contract, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
        object.__setattr__(self, "contract_digest", digest)
        return self

    @property
    def name(self) -> str:
        """Registered transformer name from the A2UI manifest."""
        return self.registered.manifest.name

    def validate_params(self, params: Mapping[str, Any]) -> dict[str, Any]:
        """Validate raw JSON params through the host model in strict mode.

        Returns the normalized JSON params (``model_dump(mode="json")``);
        never invokes the curated function (§2.5).
        """
        try:
            model = self.params_model.model_validate(dict(params), strict=True)
        except ValidationError as exc:
            raise ValueError("TRANSFORM_INVALID_PARAMS: params failed host validation") from exc
        normalized = model.model_dump(mode="json")
        _json_stable(normalized)
        return normalized

    def describe(self) -> dict[str, Any]:
        """Discovery payload: name/version/digest/schema/effects; never code or callables."""
        return {
            "name": self.name,
            "version": self.version,
            "code_digest": self.code_digest,
            "contract_digest": self.contract_digest,
            "description": self.registered.manifest.description,
            "params_schema": self.params_model.model_json_schema(),
            "requires_columns": {
                alias: list(columns) for alias, columns in self.registered.manifest.requires_columns.items()
            },
            "writes_columns": sorted(self.writes_columns),
            "output_dtypes": dict(sorted(self.output_dtypes.items())),
            "changes_rows": self.changes_rows,
            "optimizable_params": {
                name: domain.model_dump(mode="json") for name, domain in self.optimizable_params.items()
            },
        }


@dataclass
class _Candidate:
    """One evaluated candidate: frame, shared metrics, constraint outcomes and score."""

    assignment: Dict[str, Any]
    actions: List[Action]
    frame: pd.DataFrame
    metrics: Dict[str, Dict]
    constraints: List[ConstraintEvaluation]
    violations: List[str]
    score: float
    labels: Tuple[str, ...] = ()
    projection: Optional[pd.DataFrame] = None

    @property
    def feasible(self) -> bool:
        """True when every constraint is satisfied; undefined constraints never pass."""
        return all(evaluation.status == "satisfied" for evaluation in self.constraints)

    def tie_key(self) -> Tuple[Any, ...]:
        """Fewer decisions first, then stable lexicographic ID order."""
        chosen = tuple(sorted(str(k) for k, v in self.assignment.items() if v != 0)) + self.labels
        values = tuple(str(self.assignment[k]) for k in sorted(self.assignment, key=str))
        return (len(chosen), chosen, values)


# ===== What-If DSL =====

class WhatIfDSL:
    """Compose validated tabular changes while preserving the original dataframe."""

    def __init__(
        self,
        df: pd.DataFrame,
        name: str = "scenario",
        *,
        definition: Optional[ScenarioDefinition] = None,
        transforms: Optional[Mapping[str, CuratedTransformRegistration]] = None,
    ):
        """Snapshot scalar data and host-authorized registrations; validate references, schema and params (§2)."""
        self.df = df.copy()
        self.base_df = df.copy()
        self.name = name

        # Calculator for derived metrics
        self.calculator = MetricsCalculator()
        self.optimizer = None  # Initialize after registering metrics

        self.objectives: List[Objective] = []
        self.constraints: List[Constraint] = []
        self.possible_actions: List[Action] = []
        self.applied_actions: List[Action] = []

        # M3: canonical scenario state. The synchronous DSL accepts an
        # explicit mapping of already-authorized registrations; authorization
        # itself is the caller's responsibility (§2.2).
        self.definition = definition
        self.entity_key: List[str] = list(definition.entity_key) if definition is not None else []
        self._transforms: Dict[str, CuratedTransformRegistration] = dict(transforms or {})
        for key, registration in self._transforms.items():
            if registration.name != key:
                raise ValueError(
                    f"INVALID_TRANSFORM_CONFIG: registration key '{key}' does not match " "its manifest name"
                )
        self.fixed_actions: List[ScenarioAction] = []
        self.decisions: List[DecisionVariable] = []
        self._action_log: List[Dict[str, Any]] = []
        self._masks_valid = True
        if definition is not None:
            for metric in definition.metrics:
                self.calculator.register_definition(metric)
            # Prevalidate the whole batch before any mutation: one invalid
            # action invalidates the batch and nothing is applied (§2.1).
            for action in definition.actions:
                self.add_action(action)
            for decision in definition.decisions:
                self.add_decision(decision)

    def register_derived_metric(self, name: str, formula: str, description: str = ""):
        """Register a derived metric"""
        self.calculator.register_metric(name, formula, description)
        return self

    def initialize_optimizer(self):
        """Initialize optimizer after registering metrics"""
        if self.optimizer is None:
            self.optimizer = ScenarioOptimizer(self.base_df, self.calculator)
        return self

    # ===== Objective Definition =====

    def minimize(self, metric: str, weight: float = 1.0) -> 'WhatIfDSL':
        """Minimize a metric"""
        self.objectives.append(
            Objective(metric=metric, type=ObjectiveType.MINIMIZE, weight=weight)
        )
        return self

    def maximize(self, metric: str, weight: float = 1.0) -> 'WhatIfDSL':
        """Maximize a metric"""
        self.objectives.append(
            Objective(metric=metric, type=ObjectiveType.MAXIMIZE, weight=weight)
        )
        return self

    def target(self, metric: str, value: float, weight: float = 1.0) -> 'WhatIfDSL':
        """Reach a target value"""
        self.objectives.append(
            Objective(
                metric=metric,
                type=ObjectiveType.TARGET,
                target_value=value,
                weight=weight
            )
        )
        return self

    # ===== Constraint Definition =====

    def constrain_change(
        self, metric: str, max_pct: float, *, scope: Literal["overall", "per_period"] = "overall"
    ) -> 'WhatIfDSL':
        """Constraint: metric cannot change more than X%"""
        self.constraints.append(
            Constraint(metric=metric, type=ConstraintType.MAX_CHANGE, value=max_pct, scope=scope)
        )
        return self

    def constrain_min(
        self, metric: str, min_value: float, *, scope: Literal["overall", "per_period"] = "overall"
    ) -> 'WhatIfDSL':
        """Constraint: metric must stay above X"""
        self.constraints.append(
            Constraint(metric=metric, type=ConstraintType.MIN_VALUE, value=min_value, scope=scope)
        )
        return self

    def constrain_max(
        self, metric: str, max_value: float, *, scope: Literal["overall", "per_period"] = "overall"
    ) -> 'WhatIfDSL':
        """Constraint: metric must stay below X"""
        self.constraints.append(
            Constraint(metric=metric, type=ConstraintType.MAX_VALUE, value=max_value, scope=scope)
        )
        return self

    def constrain_ratio(
        self,
        metric: str,
        reference: str,
        max_ratio: float,
        *,
        scope: Literal["overall", "per_period"] = "overall",
    ) -> 'WhatIfDSL':
        """Constraint: ratio between two metrics"""
        self.constraints.append(
            Constraint(
                metric=metric,
                type=ConstraintType.RATIO,
                value=max_ratio,
                reference_metric=reference,
                scope=scope,
            )
        )
        return self

    # ===== Possible Actions Definition =====

    def can_close_regions(self, regions: Optional[List[str]] = None) -> 'WhatIfDSL':
        """Define that regions can be closed"""
        if regions is None:
            if 'region' in self.df.columns:
                regions = self.df['region'].unique().tolist()
            else:
                return self

        for region in regions:
            self.possible_actions.append(
                Action(
                    name=f"close_{region}",
                    column="region",
                    operation="exclude",
                    value=region,
                    cost=1.0  # Cost of closing a region
                )
            )
        return self

    def can_exclude_values(
        self,
        column: str,
        values: Optional[List[str]] = None
    ) -> 'WhatIfDSL':
        """Define that specific values can be excluded from a column (generic version of can_close_regions)"""
        if values is None:
            if column in self.df.columns:
                values = self.df[column].unique().tolist()
            else:
                return self

        for value in values:
            self.possible_actions.append(
                Action(
                    name=f"exclude_{column}_{value}",
                    column=column,
                    operation="exclude",
                    value=value,
                    cost=1.0  # Cost of excluding a value
                )
            )
        return self

    def can_adjust_metric(
        self,
        metric: str,
        min_pct: float = -50,
        max_pct: float = 50,
        group_by: Optional[str] = None
    ) -> 'WhatIfDSL':
        """
        Define that a metric can be adjusted.
        
        Args:
            metric: Metric to adjust
            min_pct: Minimum % change
            max_pct: Maximum % change
            group_by: Optional column to group by (e.g. 'region' or 'Project')
        """
        if group_by and group_by in self.df.columns:
            groups = self.df[group_by].unique()
            for group in groups:
                # One decision per group: the percentages are alternatives.
                group_key = f"adjust:{metric}:{group_by}:{group}"
                for pct in _percentage_steps(min_pct, max_pct):
                    self.possible_actions.append(
                        Action(
                            name=f"adjust_{metric}_{group}_{pct:.0f}pct",
                            column=metric,
                            operation="scale_group",
                            value={'group_col': group_by, 'group_val': group, 'scale': 1 + pct / 100},
                            cost=abs(pct) / 100,  # Cost proportional to change
                            alternative_group=group_key
                        )
                    )
        else:
            group_key = f"adjust:{metric}"
            for pct in _percentage_steps(min_pct, max_pct):
                self.possible_actions.append(
                    Action(
                        name=f"adjust_{metric}_{pct:.0f}pct",
                        column=metric,
                        operation="scale",
                        value=1 + pct / 100,
                        cost=abs(pct) / 100,
                        alternative_group=group_key
                    )
                )
        return self

    def can_scale_proportional(
        self,
        base_column: str,
        affected_columns: List[str],
        min_pct: float = -50,
        max_pct: float = 100,
        group_by: Optional[str] = None
    ) -> 'WhatIfDSL':
        """
        Allow scaling a base metric and adjust others proportionally.

        Example: Increase 'visits' and have 'revenue' and 'expenses' scale
        according to revenue_per_visit and expenses_per_visit.

        Args:
            base_column: Base column to scale (e.g., 'visits')
            affected_columns: Columns that adjust proportionally (e.g., ['revenue', 'expenses'])
            min_pct: Minimum % change
            max_pct: Maximum % change
            group_by: Optional column to group by
        """
        if group_by and group_by in self.df.columns:
            groups = self.df[group_by].unique()
            for group in groups:
                group_key = f"scale_proportional:{base_column}:{group_by}:{group}"
                for pct in _percentage_steps(min_pct, max_pct):
                    self.possible_actions.append(
                        Action(
                            name=f"scale_{base_column}_{group}_{pct:.0f}pct",
                            column=base_column,
                            operation="scale_proportional_group",
                            value={
                                'group_col': group_by,
                                'group_val': group,
                                'scale': 1 + pct / 100,
                                'affected': affected_columns
                            },
                            cost=abs(pct) / 50,
                            affects_derived=True,
                            alternative_group=group_key
                        )
                    )
        else:
            group_key = f"scale_proportional:{base_column}"
            for pct in _percentage_steps(min_pct, max_pct):
                self.possible_actions.append(
                    Action(
                        name=f"scale_{base_column}_{pct:.0f}pct",
                        column=base_column,
                        operation="scale_proportional",
                        value={
                            'scale': 1 + pct / 100,
                            'affected': affected_columns
                        },
                        cost=abs(pct) / 50,
                        affects_derived=True,
                        alternative_group=group_key
                    )
                )
        return self

    def can_scale_entity(
        self,
        entity_column: str,
        target_columns: List[str],
        entities: Optional[List[str]] = None,
        min_pct: float = -100,
        max_pct: float = 100
    ) -> 'WhatIfDSL':
        """
        Allow scaling specific entities (rows) by a percentage.

        Example: Scale Project 'Belkin' Revenue and Expenses by -50%
        This creates actions that filter by entity_column and scale target_columns.

        Args:
            entity_column: Column to filter by (e.g., 'Project', 'region')
            target_columns: Columns to scale (e.g., ['Revenue', 'Expenses'])
            entities: Specific entities to allow scaling. If None, uses all unique values.
            min_pct: Minimum % change (e.g., -50 for "reduce to 50%")
            max_pct: Maximum % change
        """
        if entities is None:
            if entity_column in self.df.columns:
                entities = self.df[entity_column].unique().tolist()
            else:
                return self

        for entity in entities:
            # One decision per entity; different entities stay independent.
            group_key = f"scale_entity:{entity_column}:{entity}"
            for pct in _percentage_steps(min_pct, max_pct):
                self.possible_actions.append(
                    Action(
                        name=f"scale_{entity}_{pct:.0f}pct",
                        column=entity_column,
                        operation="scale_by_value",
                        value={
                            'filter_column': entity_column,
                            'filter_value': entity,
                            'scale': 1 + pct / 100,
                            'affected_columns': target_columns
                        },
                        cost=abs(pct) / 100,
                        alternative_group=group_key
                    )
                )
        return self

    # ===== Canonical scenario actions (M3) =====

    def add_action(self, action: ScenarioAction) -> "WhatIfDSL":
        """Append a fixed logical action; reject unknown keys, missing matches and conflicting effects.

        The whole batch is prevalidated before any mutation: an invalid
        action raises a coded error and the DSL keeps its previous state.
        """
        if not isinstance(action, ScenarioAction):
            action = ScenarioAction.model_validate(action)
        candidate = self.fixed_actions + [action]
        self._prevalidate_batch(candidate)
        self.fixed_actions = candidate
        return self

    def add_decision(self, decision: DecisionVariable) -> "WhatIfDSL":
        """Register one bounded choice and its dependent effects; require valid domain and finite coefficients."""
        if not isinstance(decision, DecisionVariable):
            decision = DecisionVariable.model_validate(decision)
        action_ids = {action.id for action in self.fixed_actions}
        for binding in decision.transform_bindings:
            if binding.action_id not in action_ids:
                raise ValueError(f"INVALID_ACTION: transform binding references unknown action '{binding.action_id}'")
            action = next(a for a in self.fixed_actions if a.id == binding.action_id)
            registration = self._resolve_transform(action)
            domain = registration.optimizable_params.get(binding.parameter)
            if domain is None:
                raise ValueError(
                    f"INVALID_DOMAIN: parameter '{binding.parameter}' of action '{binding.action_id}' "
                    "is not declared optimizable by the host"
                )
            # The zero-decision candidate uses offset; it must satisfy the
            # declared domain or the definition is rejected before searching.
            self._resolve_bound_parameter(domain, binding.offset, binding.coefficient, 0.0)
        self.decisions.append(decision)
        return self

    @staticmethod
    def _resolve_bound_parameter(
        domain: TransformParameterDomain, offset: float, coefficient: float, value: float
    ) -> Any:
        """Resolve ``offset + coefficient * value`` against a declared domain.

        Integer domains require an exact integral result, converted to a JSON
        int without rounding (§2.10).
        """
        resolved = offset + coefficient * value
        if not math.isfinite(resolved):
            raise ValueError("INVALID_DOMAIN: bound parameter must be finite")
        if domain.domain == "integer":
            if float(resolved) != int(resolved):
                raise ValueError(
                    "INVALID_DOMAIN: integer parameter requires an exact integral " "offset/coefficient/value product"
                )
            resolved = int(resolved)
        if resolved < domain.lower or resolved > domain.upper:
            raise ValueError(f"INVALID_DOMAIN: bound parameter {resolved} outside [{domain.lower}, {domain.upper}]")
        return resolved

    def _resolve_transform(self, action: ScenarioAction) -> CuratedTransformRegistration:
        """Return the authorized registration for a python_transform action.

        Unknown names, names absent from the authorized mapping, wrong
        versions and digest drift all fail closed with the same coded errors;
        the global catalog is never enumerated (§2.2/§2.8).
        """
        ref = action.python
        if ref is None:
            raise ValueError(f"INVALID_ACTION: action '{action.id}' is not a python_transform")
        registration = self._transforms.get(ref.transformer)
        if registration is None:
            raise ValueError(f"TRANSFORM_NOT_AVAILABLE: transform '{ref.transformer}' is not available")
        if registration.version != ref.version:
            raise ValueError(
                f"TRANSFORM_VERSION_MISMATCH: transform '{ref.transformer}' version '{ref.version}' "
                "does not match the authorized registration"
            )
        return registration

    def _prevalidate_batch(self, actions: List[ScenarioAction]) -> None:
        """Validate the whole action batch before any mutation (§2.1).

        Checks references, schema, params, selectors and conflicts against
        the immutable base snapshot; nothing is applied here.
        """
        base_columns = set(self.base_df.columns)
        derived_columns = set(self.calculator.formulas) | set(self.calculator.definitions)
        writes: Dict[str, List[ScenarioAction]] = {}
        row_mutations: List[ScenarioAction] = []
        for action in actions:
            if action.operation == "python_transform":
                registration = self._resolve_transform(action)
                # Params are validated through the host model in strict mode;
                # the function is never invoked during validation (§2.5).
                registration.validate_params(action.python.params)
                required = registration.registered.manifest.requires_columns.get(action.python.input_alias, [])
                missing = [column for column in required if column not in base_columns]
                if missing:
                    raise ValueError(
                        f"UNKNOWN_COLUMN: transform '{registration.name}' requires missing columns {missing}"
                    )
                if registration.changes_rows:
                    if not self.entity_key:
                        raise ValueError(
                            "INVALID_ACTION: a row-changing transform requires an entity key in the scenario"
                        )
                    row_mutations.append(action)
                for column in registration.writes_columns:
                    writes.setdefault(column, []).append(action)
                continue
            for row_filter in action.where:
                if row_filter.column not in base_columns:
                    raise ValueError(f"UNKNOWN_COLUMN: selector column '{row_filter.column}' is not in the base")
            if action.operation in _COLUMN_WRITING_OPERATIONS:
                if action.column not in base_columns:
                    raise ValueError(f"UNKNOWN_COLUMN: column '{action.column}' is not in the base")
                if action.column in derived_columns:
                    raise ValueError(
                        f"INVALID_ACTION: column '{action.column}' is derived; derived columns belong to the engine"
                    )
                writes.setdefault(action.column, []).append(action)
                if action.operation == "increment" and action.allocation == "weighted":
                    if action.weight_column not in base_columns:
                        raise ValueError(f"UNKNOWN_COLUMN: weight column '{action.weight_column}' is not in the base")
                for group_column in action.group_by:
                    if group_column not in base_columns:
                        raise ValueError(f"UNKNOWN_COLUMN: group_by column '{group_column}' is not in the base")
            elif action.operation == "insert_rows":
                if not self.entity_key:
                    raise ValueError("INVALID_ACTION: insert_rows requires an entity key in the scenario")
                missing_key = [key for key in self.entity_key if any(key not in row for row in action.rows)]
                if missing_key:
                    raise ValueError(f"INVALID_ACTION: insert_rows rows must carry the entity key {missing_key}")
                for row in action.rows:
                    unknown = set(row) - base_columns
                    if unknown:
                        raise ValueError(f"UNKNOWN_COLUMN: insert_rows carries unknown columns {sorted(unknown)}")
                    derived = set(row) & derived_columns
                    if derived:
                        raise ValueError(
                            f"INVALID_ACTION: derived columns {sorted(derived)} are computed, never accepted as input"
                        )
                    _json_stable(row)
                new_keys = [tuple(row[key] for key in self.entity_key) for row in action.rows]
                if len(new_keys) != len(set(new_keys)):
                    raise ValueError("DUPLICATE_KEY: insert_rows carries duplicated entity keys")
                if not self.base_df.empty and all(key in self.base_df.columns for key in self.entity_key):
                    existing = set(zip(*(self.base_df[key].tolist() for key in self.entity_key)))
                    if existing & set(new_keys):
                        raise ValueError("DUPLICATE_KEY: insert_rows collides with existing entity keys")
            elif action.operation == "remove_rows":
                row_mutations.append(action)
            elif action.operation == "scale_proportional":
                if action.column not in base_columns:
                    raise ValueError(f"UNKNOWN_COLUMN: driver column '{action.column}' is not in the base")
                for affected, relation in action.effects.items():
                    if affected not in base_columns:
                        raise ValueError(f"UNKNOWN_COLUMN: affected column '{affected}' is not in the base")
                    if relation not in self.calculator.formulas:
                        raise ValueError(
                            f"UNKNOWN_METRIC: scale_proportional relation '{relation}' is not a declared "
                            "derived metric; declare the explicit per-unit relation"
                        )
                    writes.setdefault(affected, []).append(action)
                writes.setdefault(action.column, []).append(action)
        # Conflicts: two writes on the same column require explicit compose;
        # two row mutations require explicit compose (§2.7).
        for column, writers in writes.items():
            if len(writers) > 1 and not all(writer.compose for writer in writers):
                ids = [writer.id for writer in writers]
                raise ValueError(
                    f"INVALID_ACTION: conflicting writes on column '{column}' by actions {ids}; "
                    "declare compose=True with explicit order"
                )
        if len(row_mutations) > 1 and not all(action.compose for action in row_mutations):
            ids = [action.id for action in row_mutations]
            raise ValueError(f"INVALID_ACTION: conflicting row mutations by actions {ids}; declare compose=True")

    def _select_mask(self, action: ScenarioAction, df: pd.DataFrame) -> pd.Series:
        """Return the conjunctive boolean mask for typed ``where`` filters.

        An empty selector list selects everything; zero matches are a coded
        ``NO_MATCH`` error, never a silent no-op counted as applied (§2).
        """
        mask = pd.Series(True, index=df.index)
        for row_filter in action.where:
            series = df[row_filter.column]
            op = row_filter.operator
            if op == "eq":
                mask &= series == row_filter.value
            elif op == "in":
                values = row_filter.value if isinstance(row_filter.value, list) else [row_filter.value]
                mask &= series.isin(values)
            elif op == "gt":
                mask &= series > row_filter.value
            elif op == "ge":
                mask &= series >= row_filter.value
            elif op == "lt":
                mask &= series < row_filter.value
            elif op == "le":
                mask &= series <= row_filter.value
            elif op == "is_null":
                mask &= series.isna()
            else:  # pragma: no cover - RowFilter validation forbids this
                raise ValueError(f"INVALID_ACTION: unsupported filter operator '{op}'")
        if not bool(mask.any()):
            raise ValueError(f"NO_MATCH: action '{action.id}' selector matched zero rows")
        return mask

    def _apply_scenario_action(
        self, action: ScenarioAction, df: pd.DataFrame, params: Optional[Dict[str, Any]] = None
    ) -> pd.DataFrame:
        """Apply one canonical action to a copy; never mutate the input.

        ``params`` optionally replaces the params of a ``python_transform``
        (resolved decision bindings); they are validated by the host model.
        """
        result = df.copy()
        op = action.operation
        if op == "scale":
            mask = self._select_mask(action, result)
            result[action.column] = result[action.column].astype(float)
            result.loc[mask, action.column] = result.loc[mask, action.column] * action.value
        elif op == "set_value":
            mask = self._select_mask(action, result)
            result.loc[mask, action.column] = action.value
        elif op == "increment":
            self._apply_increment(action, result)
        elif op == "insert_rows":
            self._apply_insert_rows(action, result)
        elif op == "remove_rows":
            mask = self._select_mask(action, result)
            kept = result.loc[~mask]
            if kept.empty and not action.allow_empty:
                raise ValueError(
                    f"INVALID_ACTION: remove_rows '{action.id}' would empty the frame; "
                    "declare allow_empty=True to permit it"
                )
            result = kept.reset_index(drop=True)
        elif op == "scale_proportional":
            self._apply_scale_proportional(action, result)
        elif op == "python_transform":
            result = self._apply_python_transform(action, result, params)
        else:  # pragma: no cover - ScenarioAction validation forbids this
            raise ValueError(f"UNKNOWN_OPERATION: '{op}'")
        return result

    def _apply_increment(self, action: ScenarioAction, result: pd.DataFrame) -> None:
        """Apply an increment with explicit scope/allocation; never spread a total per-row."""
        mask = self._select_mask(action, result)
        column = action.column
        result[column] = result[column].astype(float)
        if action.scope == "per_row":
            result.loc[mask, column] = result.loc[mask, column] + action.value
            return
        # scope total/per_group: distribute the declared delta by allocation.
        if action.scope == "total":
            groups = [(None, mask)]
        else:
            grouped = result.loc[mask].groupby(list(action.group_by), sort=False)
            groups = []
            for _, members in grouped:
                member_mask = pd.Series(False, index=result.index)
                member_mask.loc[members.index] = True
                groups.append((None, member_mask))
        for _, group_mask in groups:
            count = int(group_mask.sum())
            if count == 0:
                continue
            if action.allocation == "equal":
                share = action.value / count
                result.loc[group_mask, column] = result.loc[group_mask, column] + share
            else:  # weighted
                weights = result.loc[group_mask, action.weight_column].astype(float)
                if not np.isfinite(weights.to_numpy()).all() or (weights < 0).any():
                    raise ValueError(
                        f"INVALID_ACTION: weight column '{action.weight_column}' must be finite and non-negative"
                    )
                total_weight = float(weights.sum())
                if total_weight <= 0:
                    raise ValueError(f"INVALID_ACTION: weight column '{action.weight_column}' must have a positive sum")
                result.loc[group_mask, column] = result.loc[group_mask, column] + action.value * weights / total_weight

    def _apply_insert_rows(self, action: ScenarioAction, result: pd.DataFrame) -> None:
        """Insert complete base-schema rows; derived columns are recomputed by the engine."""
        base_columns = [column for column in result.columns if column not in set(self.calculator.formulas)]
        new_rows = []
        for row in action.rows:
            full = {column: row.get(column) for column in base_columns}
            new_rows.append(full)
        addition = pd.DataFrame(new_rows, columns=result.columns)
        combined = pd.concat([result, addition], ignore_index=True)
        # Replace the frame contents in place so the caller's copy is updated.
        result.drop(result.index, inplace=True)
        for column in list(result.columns):
            result.drop(columns=[column], inplace=True)
        for column in combined.columns:
            result[column] = combined[column].to_numpy()
        # Insert/remove invalidates cached masks (§2 P2 note).
        self._masks_valid = False

    def _apply_scale_proportional(self, action: ScenarioAction, result: pd.DataFrame) -> None:
        """Scale the driver and adjust affected columns by base-anchored per-unit ratios."""
        mask = self._select_mask(action, result)
        driver = action.column
        # Ratios are anchored to the base and aligned by entity key (or by
        # position when no key is declared); rows without a base ratio fail
        # before any mutation (§2 scale_proportional).
        base_with_derived = self.calculator.add_to_dataframe(self.base_df)
        key = self.entity_key[0] if len(self.entity_key) == 1 else None
        result[driver] = result[driver].astype(float)
        result.loc[mask, driver] = result.loc[mask, driver] * action.value
        for affected, relation in action.effects.items():
            per_unit = base_with_derived[relation]
            if key is not None and key in result.columns and key in base_with_derived.columns:
                ratio_by_key = dict(zip(base_with_derived[key].tolist(), per_unit.tolist()))
                aligned = result[key].map(ratio_by_key)
            else:
                aligned = per_unit.reindex(result.index)
            if aligned.isna().any():
                raise ValueError(
                    f"NO_MATCH: scale_proportional relation '{relation}' has no base ratio for every "
                    "selected row; new rows require an explicit ratio"
                )
            result[affected] = result[driver].to_numpy() * aligned.to_numpy()

    def _apply_python_transform(
        self, action: ScenarioAction, result: pd.DataFrame, params_override: Optional[Dict[str, Any]] = None
    ) -> pd.DataFrame:
        """Execute one authorized curated function on copied scalar data/params.

        The selected DataFrame output is validated (size, schema, keys,
        declared effects) before adoption; any failure discards the batch
        without truncation or partial mutation (§2.5–§2.7).
        """
        registration = self._resolve_transform(action)
        ref = action.python
        params = registration.validate_params(ref.params if params_override is None else params_override)
        # Deep scalar copy of the frame and params: the function can mutate
        # its inputs without affecting the working frame or the batch.
        frame_copy = _scalarize_frame(result)
        params_copy = _json_stable(params)
        try:
            output = registration.registered({ref.input_alias: frame_copy}, params_copy)
        except ValueError:
            raise
        except Exception as exc:
            logger.warning("Curated transform '%s' failed: %s", registration.name, type(exc).__name__)
            raise ValueError(f"TRANSFORM_FAILED: transform '{registration.name}' failed") from exc
        if not isinstance(output, Mapping):
            raise ValueError(f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' must return a mapping")
        if ref.output not in output:
            raise ValueError(
                f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' output lacks key '{ref.output}'"
            )
        selected = output[ref.output]
        if not isinstance(selected, pd.DataFrame):
            raise ValueError(
                f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' output '{ref.output}' "
                "must be a DataFrame"
            )
        return self._validate_curated_output(action, registration, result, selected)

    def _validate_curated_output(
        self,
        action: ScenarioAction,
        registration: CuratedTransformRegistration,
        input_frame: pd.DataFrame,
        output: pd.DataFrame,
    ) -> pd.DataFrame:
        """Validate a curated output frame before adoption (§2.6).

        Size/bytes, schema, keys, declared effects and domains are checked;
        exceeding limits is RESOURCE_LIMIT, never truncation.
        """
        if len(output) > _CURATED_MAX_ROWS or _frame_nbytes(output) > _CURATED_MAX_BYTES:
            raise ValueError(f"RESOURCE_LIMIT: transform '{registration.name}' output exceeds row/byte limits")
        if output.empty and not action.allow_empty:
            raise ValueError(
                f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' returned an empty frame; "
                "declare allow_empty=True to permit it"
            )
        if output.columns.duplicated().any():
            raise ValueError(f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' returned duplicated columns")
        derived_columns = set(self.calculator.formulas) | set(self.calculator.definitions)
        writes = set(registration.writes_columns)
        base_columns = [column for column in input_frame.columns if column not in derived_columns]
        for column in output.columns:
            if column in derived_columns:
                raise ValueError(f"TRANSFORM_INVALID_OUTPUT: derived column '{column}' belongs to the engine")
            if column not in base_columns and column not in writes:
                raise ValueError(f"TRANSFORM_INVALID_OUTPUT: new column '{column}' is not declared in writes_columns")
        missing_base = [column for column in base_columns if column not in output.columns]
        if missing_base:
            raise ValueError(f"TRANSFORM_INVALID_OUTPUT: output drops base columns {missing_base}")
        # Declared dtype families for changed/new columns (§2.6).
        for column, declared in registration.output_dtypes.items():
            if column in output.columns and _dtype_family(output[column].dtype) != declared:
                raise ValueError(
                    f"TRANSFORM_INVALID_OUTPUT: column '{column}' dtype does not match declared '{declared}'"
                )
        # Undeclared columns keep their dtype family.
        for column in base_columns:
            if column in writes or column not in output.columns:
                continue
            if _dtype_family(output[column].dtype) != _dtype_family(input_frame[column].dtype):
                raise ValueError(f"TRANSFORM_INVALID_OUTPUT: undeclared dtype change on column '{column}'")
        # Row-set and key integrity.
        if self.entity_key and all(key in output.columns for key in self.entity_key):
            out_keys = list(zip(*(output[key].tolist() for key in self.entity_key)))
            if len(out_keys) != len(set(out_keys)):
                raise ValueError(f"DUPLICATE_KEY: transform '{registration.name}' returned duplicated entity keys")
            if not registration.changes_rows:
                in_keys = list(zip(*(input_frame[key].tolist() for key in self.entity_key)))
                if len(output) != len(input_frame) or set(out_keys) != set(in_keys):
                    raise ValueError(
                        f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' must preserve "
                        "entity keys and cardinality (changes_rows=False)"
                    )
                # Undeclared columns stay equal by key on preserved rows.
                in_lookup = {key: i for i, key in enumerate(in_keys)}
                for column in base_columns:
                    if column in writes or column not in output.columns:
                        continue
                    for position, key in enumerate(out_keys):
                        before = input_frame[column].iloc[in_lookup[key]]
                        after = output[column].iloc[position]
                        if bool(before != after) and not (pd.isna(before) and pd.isna(after)):
                            raise ValueError(f"TRANSFORM_INVALID_OUTPUT: undeclared change on column '{column}'")
        elif not registration.changes_rows and len(output) != len(input_frame):
            raise ValueError(
                f"TRANSFORM_INVALID_OUTPUT: transform '{registration.name}' changed row count "
                "without changes_rows=True"
            )
        if registration.changes_rows and not (
            self.entity_key and all(key in output.columns for key in self.entity_key)
        ):
            raise ValueError(
                f"TRANSFORM_INVALID_OUTPUT: row-changing transform '{registration.name}' requires "
                "the entity key in its output"
            )
        # Reject nested mutable cells in the adopted frame.
        for column in output.columns:
            if output[column].dtype == object:
                for cell in output[column].tolist():
                    if isinstance(cell, (list, dict, set)):
                        raise ValueError(f"TRANSFORM_INVALID_OUTPUT: column '{column}' carries nested mutable objects")
        adopted = output.copy().reset_index(drop=True)
        self._masks_valid = False
        return adopted

    def _apply_action(self, action: "Action | ScenarioAction", df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        """Apply to a copy; reject invalid/oversize curated output, undeclared effects and partial mutation."""
        if isinstance(action, ScenarioAction):
            working = self.df.copy() if df is None else df.copy()
            return self._apply_scenario_action(action, working)
        df = self.df.copy() if df is None else df.copy()

        if action.operation == "exclude":
            df = df[df[action.column] != action.value]

        elif action.operation == "scale":
            df[action.column] = df[action.column].astype(float)
            df[action.column] = df[action.column] * action.value

        elif action.operation == "scale_group":
            group_col = action.value['group_col']
            group_val = action.value['group_val']
            scale = action.value['scale']
            mask = df[group_col] == group_val
            # Convert column to float first to avoid dtype warnings
            df[action.column] = df[action.column].astype(float)
            df.loc[mask, action.column] = df.loc[mask, action.column] * scale

        elif action.operation == "scale_proportional":
            # Scale base column
            scale = action.value['scale']
            df[action.column] = df[action.column].astype(float)
            df[action.column] = df[action.column] * scale

            # Calculate derived metrics before the change
            df_with_derived = self.calculator.add_to_dataframe(self.base_df)

            # Adjust affected columns proportionally
            for affected_col in action.value['affected']:
                # Look for related derived metric (e.g., revenue_per_visit)
                derived_metric = f"{affected_col}_per_{action.column}"

                if derived_metric in self.calculator.formulas:
                    # Calculate value per base unit
                    per_unit = df_with_derived[derived_metric].values
                    # Apply to new base column values
                    df[affected_col] = df[action.column].values * per_unit

        elif action.operation == "scale_proportional_group":
            group_col = action.value['group_col']
            group_val = action.value['group_val']
            scale = action.value['scale']
            mask = df[group_col] == group_val

            # Scale base column in group
            # Convert column to float first to avoid dtype warnings
            df[action.column] = df[action.column].astype(float)
            df.loc[mask, action.column] = df.loc[mask, action.column] * scale

            # Calculate derived metrics
            df_with_derived = self.calculator.add_to_dataframe(self.base_df)

            # Adjust affected columns in group
            for affected_col in action.value['affected']:
                derived_metric = f"{affected_col}_per_{action.column}"

                if derived_metric in self.calculator.formulas:
                    per_unit = df_with_derived.loc[mask, derived_metric].values
                    df.loc[mask, affected_col] = df.loc[mask, action.column].values * per_unit

        elif action.operation == "set_value":
            df[action.column] = action.value

        elif action.operation == "scale_by_value":
            # Scale values of target column(s) only for rows matching a filter
            filter_col = action.value['filter_column']
            filter_val = action.value['filter_value']
            scale = action.value['scale']
            affected = action.value.get('affected_columns', [])

            mask = df[filter_col] == filter_val

            # Scale all affected columns
            for col in affected:
                if col in df.columns:
                    df[col] = df[col].astype(float)
                    df.loc[mask, col] = df.loc[mask, col] * scale

        return df

    # ===== Optimization =====

    def solve(
        self,
        max_actions: int = 5,
        algorithm: str = "greedy",
        *,
        mode: str = "auto",
        limits: Optional[ExecutionLimits] = None,
    ) -> ScenarioResult:
        """Apply fixed actions or optimize bounded choices; report truthful status.

        Args:
            max_actions: Maximum number of legacy actions / greedy rounds.
            algorithm: ``greedy`` (heuristic), ``exhaustive`` (complete search)
                or ``genetic`` (deprecated alias of ``exhaustive``).
            mode: ``simulate`` applies every fixed action and checks the final
                state; ``optimize`` searches bounded decisions; ``auto`` picks
                ``optimize`` only when objectives or decisions exist
                (constraints alone never activate optimization).
            limits: Host execution limits; defaults to :class:`ExecutionLimits`.

        Returns:
            A :class:`ScenarioResult` whose summary separates
            ``execution_status``, ``feasible``, ``search_complete`` and
            ``optimal``. A temporal definition also produces a separate
            ``projection_df`` while preserving the current ``result_df``.
            Without a feasible candidate ``result_df`` is ``None``.

        Raises:
            ValueError: coded errors (``AMBIGUOUS_ACTION``, ``SEARCH_SPACE_LIMIT``,
                ``RESOURCE_LIMIT``, ``INVALID_DOMAIN`` ...).
        """
        if algorithm == "genetic":
            warnings.warn(
                "algorithm='genetic' is deprecated; it is an alias of 'exhaustive'",
                DeprecationWarning,
                stacklevel=2,
            )
            algorithm = "exhaustive"
        if algorithm not in ("greedy", "exhaustive"):
            raise ValueError(f"Unknown algorithm: {algorithm}")
        limits = limits if limits is not None else ExecutionLimits()
        resolved = self._resolve_mode(mode)
        if len(self.base_df) > limits.max_rows or _frame_nbytes(self.base_df) > limits.max_input_bytes:
            raise ValueError("RESOURCE_LIMIT: input exceeds the configured row/byte limits")
        if self.optimizer is None:
            self.initialize_optimizer()
        if resolved == "simulate":
            return self._solve_simulate(max_actions, algorithm)
        if self.decisions:
            if self.possible_actions:
                raise ValueError("INVALID_ACTION: decisions cannot be combined with legacy possible actions")
            return self._solve_decisions(max_actions, algorithm, limits)
        if algorithm == "greedy":
            return self._solve_greedy(max_actions, limits)
        return self._solve_exhaustive(max_actions, limits)

    def _resolve_mode(self, mode: str) -> str:
        """Resolve ``auto`` explicitly; constraints alone do not activate optimization."""
        if mode not in ("auto", "simulate", "optimize"):
            raise ValueError(f"INVALID_ACTION: unknown mode '{mode}'")
        if mode == "auto":
            return "optimize" if (self.objectives or self.decisions) else "simulate"
        return mode

    # ----- shared candidate machinery -----

    def _start_frame(self) -> pd.DataFrame:
        """Frame every search starts from: fixed actions replayed once, else the base copy."""
        if self.fixed_actions:
            return self._replay({})
        return self.df.copy()

    def _resolve_action(
        self, action: ScenarioAction, assignment: Mapping[str, Any]
    ) -> Tuple[ScenarioAction, Optional[Dict[str, Any]]]:
        """Resolve decision bindings for one action (once per candidate).

        Increment-style bindings set ``value = sum(offset + coefficient * x)``;
        curated bindings set the declared parameter to
        ``offset + coefficient * x`` validated against the host domain.
        """
        value_total: Optional[float] = None
        params: Optional[Dict[str, Any]] = None
        registration: Optional[CuratedTransformRegistration] = None
        for decision in self.decisions:
            x = assignment.get(decision.id, 0)
            for binding in decision.bindings:
                if binding.get("action_id") == action.id:
                    contribution = float(binding.get("offset", 0.0)) + float(binding.get("coefficient", 1.0)) * x
                    value_total = (value_total or 0.0) + contribution
            for tb in decision.transform_bindings:
                if tb.action_id != action.id:
                    continue
                if registration is None:
                    registration = self._resolve_transform(action)
                domain = registration.optimizable_params[tb.parameter]
                if params is None:
                    params = dict(action.python.params)
                params[tb.parameter] = self._resolve_bound_parameter(domain, tb.offset, tb.coefficient, x)
        if value_total is not None:
            if not math.isfinite(value_total):
                raise ValueError("INVALID_DOMAIN: bound action value must be finite")
            action = action.model_copy(update={"value": value_total})
        return action, params

    def _replay(self, assignment: Mapping[str, Any]) -> pd.DataFrame:
        """Replay every fixed action exactly once, in declared order, from the immutable base."""
        working = self.base_df.copy()
        for action in self.fixed_actions:
            resolved, params = self._resolve_action(action, assignment)
            working = self._apply_scenario_action(resolved, working, params)
        return working

    def _validate_decisions(self, limits: ExecutionLimits) -> Dict[str, List[Any]]:
        """Validate bindings/domains before searching and return each decision's option list.

        The zero (not chosen) option comes first so the empty combination is
        always a candidate; binding resolution at every option is validated
        against the host domain before any candidate runs.
        """
        actions = {action.id: action for action in self.fixed_actions}
        seen_params = set()
        options: Dict[str, List[Any]] = {}
        for decision in self.decisions:
            for binding in decision.bindings:
                target = actions.get(binding.get("action_id"))
                if target is None:
                    raise ValueError("INVALID_ACTION: decision binding references an unknown action")
                if target.operation not in ("scale", "increment", "set_value"):
                    raise ValueError(
                        f"UNSUPPORTED_PARAMETER: action '{target.id}' operation '{target.operation}' "
                        "cannot take a decision binding"
                    )
            for tb in decision.transform_bindings:
                key = (tb.action_id, tb.parameter)
                if key in seen_params:
                    raise ValueError(f"INVALID_ACTION: duplicate binding on parameter '{tb.parameter}'")
                seen_params.add(key)
            count = int(math.floor((decision.upper - decision.lower) / decision.step + 1e-9)) + 1
            if count > limits.max_evaluations:
                raise ValueError("SEARCH_SPACE_LIMIT: decision domain exceeds the evaluation budget; narrow it")
            integer = decision.domain == "integer"
            values: List[Any] = []
            for i in range(count):
                raw = decision.lower + i * decision.step
                values.append(int(raw) if integer else float(raw))
            ordered = [0 if integer else 0.0] + [v for v in values if v != 0]
            for value in ordered:
                self._resolve_action_bindings_domain(decision, value)
            options[decision.id] = ordered
        return options

    def _resolve_action_bindings_domain(self, decision: DecisionVariable, value: Any) -> None:
        """Raise ``INVALID_DOMAIN`` when ``value`` resolves outside a host-declared parameter domain."""
        for tb in decision.transform_bindings:
            action = next(a for a in self.fixed_actions if a.id == tb.action_id)
            domain = self._resolve_transform(action).optimizable_params[tb.parameter]
            self._resolve_bound_parameter(domain, tb.offset, tb.coefficient, value)

    def _candidate(
        self,
        frame: pd.DataFrame,
        assignment: Mapping[str, Any],
        actions: List[Action],
        labels: Tuple[str, ...] = (),
    ) -> "_Candidate":
        """Evaluate a materialized frame once for metrics, constraints and objectives."""
        projection: Optional[pd.DataFrame] = None
        if self.definition is not None and self.definition.temporal is not None:
            base_with_metrics = self.calculator.add_to_dataframe(self.base_df)
            frame_with_metrics = self.calculator.add_to_dataframe(frame)
            projection = project_scenario(
                base_with_metrics,
                frame_with_metrics,
                self.definition.temporal,
                self.definition.metrics,
            )
            metrics = self.optimizer.evaluate_scenario(frame)
            metrics.update(self._projection_metrics(projection))
            assessed = self._assess_projected_constraints(metrics, projection)
            score = self.optimizer.objective_function(frame, self.objectives, metrics=metrics)
        else:
            if any(constraint.scope == "per_period" for constraint in self.constraints):
                raise ValueError("INVALID_DOMAIN: per_period constraints require a temporal scenario definition")
            metrics, assessed, score = self.optimizer.evaluate_candidate(frame, self.constraints, self.objectives)
        return _Candidate(
            assignment=dict(assignment),
            labels=labels,
            actions=actions,
            frame=frame,
            metrics=metrics,
            constraints=[evaluation for evaluation, _ in assessed],
            violations=[message for evaluation, message in assessed if evaluation.status != "satisfied"],
            score=score,
            projection=projection,
        )

    def _projection_definition(self, metric: str) -> Optional[MetricDefinition]:
        """Return the temporal metric declaration with the requested name."""
        if self.definition is None:
            return None
        return next((definition for definition in self.definition.metrics if definition.name == metric), None)

    def _projection_value(
        self,
        projection: pd.DataFrame,
        metric: str,
        suffix: Literal["base", "scenario"],
        period: Optional[pd.Timestamp] = None,
    ) -> Optional[float]:
        """Aggregate one projected metric for a period or the full horizon."""
        definition = self._projection_definition(metric)
        if definition is not None and definition.horizon_aggregation == "ratio_of_sums":
            numerator = self._projection_value(projection, definition.numerator, suffix, period)
            denominator = self._projection_value(projection, definition.denominator, suffix, period)
            if numerator is None or denominator in (None, 0):
                return None
            return numerator / denominator

        column = f"{metric}_{suffix}"
        if column not in projection.columns:
            return None
        selected = projection if period is None else projection.loc[projection["period_start"] == period]
        if period is None:
            temporal = self.definition.temporal
            kind = temporal.column_kinds.get(metric)
            use_last = kind == "stock" or (definition is not None and definition.horizon_aggregation == "last")
            if use_last and not selected.empty:
                last_period = selected["period_start"].max()
                selected = selected.loc[selected["period_start"] == last_period]
        series = selected[column]
        if series.isna().any():
            return None
        return float(series.sum())

    @staticmethod
    def _metric_delta(baseline: Optional[float], value: Optional[float]) -> Dict[str, Any]:
        """Build the optimizer-compatible delta mapping for two aggregates."""
        if baseline is None or value is None:
            return {"value": value, "change": None, "pct_change": None, "reason": "UNDEFINED_METRIC"}
        change = value - baseline
        if baseline == 0:
            pct_change = 0.0 if change == 0 else None
            reason = None if change == 0 else "ZERO_BASELINE"
        else:
            pct_change = change / abs(baseline) * 100
            reason = None
        output: Dict[str, Any] = {"value": value, "change": change, "pct_change": pct_change}
        if reason is not None:
            output["reason"] = reason
        return output

    def _projection_metrics(
        self, projection: pd.DataFrame, period: Optional[pd.Timestamp] = None
    ) -> Dict[str, Dict[str, Any]]:
        """Aggregate all declared projected metrics with flow/stock/ratio semantics."""
        temporal = self.definition.temporal
        names = list(temporal.column_kinds)
        names.extend(
            definition.name
            for definition in self.definition.metrics
            if definition.horizon_aggregation == "ratio_of_sums" and definition.name not in names
        )
        metrics: Dict[str, Dict[str, Any]] = {}
        for name in names:
            baseline = self._projection_value(projection, name, "base", period)
            value = self._projection_value(projection, name, "scenario", period)
            metrics[name] = self._metric_delta(baseline, value)
        return metrics

    def _assess_projected_constraints(
        self,
        metrics: Dict[str, Dict[str, Any]],
        projection: pd.DataFrame,
    ) -> List[Tuple[ConstraintEvaluation, str]]:
        """Evaluate overall and per-period constraints against one projection."""
        assessed: List[Tuple[ConstraintEvaluation, str]] = []
        for constraint in self.constraints:
            if constraint.scope == "overall":
                for evaluation, message in self.optimizer.assess_constraints(metrics, [constraint]):
                    assessed.append((evaluation.model_copy(update={"scope": "overall"}), message))
                continue
            if constraint.scope != "per_period":
                raise ValueError(f"INVALID_DOMAIN: unknown constraint scope '{constraint.scope}'")
            periods = pd.date_range(
                self.definition.temporal.start,
                self.definition.temporal.end,
                freq=self.definition.temporal.frequency,
                inclusive="left",
            )
            for period in periods:
                period_metrics = self._projection_metrics(projection, period)
                for evaluation, message in self.optimizer.assess_constraints(period_metrics, [constraint]):
                    scoped = evaluation.model_copy(update={"scope": "per_period", "period": period.date()})
                    scoped_message = f"{period.date().isoformat()}: {message}" if message else ""
                    assessed.append((scoped, scoped_message))
        return assessed

    @staticmethod
    def _better(candidate: "_Candidate", best: Optional["_Candidate"]) -> bool:
        """Deterministic preference: score, then fewer decisions, then stable ID order."""
        if best is None:
            return True
        tolerance = 1e-12 * max(1.0, abs(best.score))
        if candidate.score > best.score + tolerance:
            return True
        if candidate.score < best.score - tolerance:
            return False
        return candidate.tie_key() < best.tie_key()

    def _finalize(
        self,
        best: Optional["_Candidate"],
        *,
        algorithm: str,
        mode: str,
        status: str,
        search_complete: bool,
        optimal: bool,
        started: float,
        start_evaluations: int,
        notes: List[str],
    ) -> ScenarioResult:
        """Build the result and its summary from the already evaluated best candidate."""
        feasible = bool(best is not None and best.feasible)
        warnings_out = list(notes)
        if best is not None and not best.feasible:
            warnings_out.extend(best.violations)
        assumptions: Dict[str, Any] = {"resolved_mode": mode, "algorithm": algorithm, "search_seed": "deterministic"}
        for metric, scale in self.optimizer.default_scales.items():
            assumptions[f"objective_scale.{metric}"] = scale
        metrics_out: Dict[str, MetricDelta] = {}
        transforms: List[TransformProvenance] = []
        if best is not None:
            for metric, data in best.metrics.items():
                value = ScenarioOptimizer._finite_or_none(data.get("value"))
                change = ScenarioOptimizer._finite_or_none(data.get("change"))
                baseline = (
                    None if value is None or change is None else ScenarioOptimizer._finite_or_none(value - change)
                )
                metrics_out[str(metric)] = MetricDelta(
                    baseline=baseline,
                    value=value,
                    change=change,
                    pct_change=ScenarioOptimizer._finite_or_none(data.get("pct_change")),
                    reason=data.get("reason"),
                )
            for decision_id, chosen in best.assignment.items():
                assumptions[f"decision.{decision_id}"] = chosen
            for action in self.fixed_actions[:50]:
                if action.operation != "python_transform":
                    continue
                resolved, params = self._resolve_action(action, best.assignment)
                registration = self._resolve_transform(action)
                transforms.append(
                    TransformProvenance(
                        action_id=action.id,
                        transformer=registration.name,
                        version=registration.version,
                        code_digest=registration.code_digest,
                        params=registration.validate_params(params if params is not None else action.python.params),
                        input_alias=action.python.input_alias,
                        output=action.python.output,
                        contract_digest=registration.contract_digest,
                    )
                )
        summary = ScenarioSummary(
            scenario_id=self.name if str(self.name).strip() else "scenario",
            run_id=uuid.uuid4().hex,
            execution_status=status,
            feasible=feasible if best is not None else False,
            search_complete=search_complete,
            optimal=optimal,
            metrics=metrics_out,
            constraints=list(best.constraints) if best is not None else [],
            actions_requested=len(self.fixed_actions) + len(self.possible_actions),
            actions_applied=len(best.actions) if best is not None else 0,
            assumptions=assumptions,
            warnings=warnings_out,
            evaluations=self.optimizer.evaluations - start_evaluations,
            elapsed_s=max(time.monotonic() - started, 0.0),
            transforms=transforms,
        )
        actions = best.actions if best is not None else []
        self.applied_actions = actions
        return ScenarioResult(
            scenario_name=self.name,
            base_df=self.base_df,
            result_df=best.frame if best is not None else None,
            actions=actions,
            optimizer=self.optimizer,
            calculator=self.calculator,
            projection_df=best.projection if best is not None else None,
            summary_cache=summary,
            _metrics_cache=best.metrics if best is not None else {},
            decision_values=dict(best.assignment) if best is not None else {},
        )

    def _exhausted(self, limits: ExecutionLimits, start_evaluations: int, deadline: float) -> bool:
        """True when the evaluation counter or the deadline stops the search."""
        return self.optimizer.evaluations - start_evaluations >= limits.max_evaluations or time.monotonic() >= deadline

    def _fixed_as_actions(self) -> List[Action]:
        """Legacy ``Action`` descriptors of the fixed actions for rendering."""
        return [
            Action(name=a.id, column=a.column or "", operation=a.operation, value=a.value) for a in self.fixed_actions
        ]

    # ----- simulate -----

    def _solve_simulate(self, max_actions: int, algorithm: str) -> ScenarioResult:
        """Apply every fixed action in order to a copy; check constraints on the final state only."""
        started = time.monotonic()
        start_evaluations = self.optimizer.evaluations
        groups: Dict[str, int] = {}
        for action in self.possible_actions:
            if action.alternative_group is not None:
                groups[action.alternative_group] = groups.get(action.alternative_group, 0) + 1
        ambiguous = sorted(group for group, count in groups.items() if count > 1)
        if ambiguous:
            raise ValueError(
                "AMBIGUOUS_ACTION: percentage ranges without an objective or an explicit decision "
                f"cannot be simulated ({ambiguous}); declare a single value, a decision or an objective"
            )
        # Every action is applied to copies first; nothing is published on failure.
        frame = self._replay({})
        legacy: List[Action] = []
        for action in self.possible_actions:
            if len(legacy) >= max_actions:
                break
            tested = self._apply_action(action, frame)
            if not tested.empty:
                legacy.append(action)
                frame = tested
        candidate = self._candidate(frame, {}, self._fixed_as_actions() + legacy)
        return self._finalize(
            candidate,
            algorithm=algorithm,
            mode="simulate",
            status="completed",
            search_complete=True,
            optimal=False,
            started=started,
            start_evaluations=start_evaluations,
            notes=[],
        )

    # ----- optimize over bounded decisions -----

    def _solve_decisions(self, max_actions: int, algorithm: str, limits: ExecutionLimits) -> ScenarioResult:
        """Search integer/real decisions bound to fixed actions; each candidate replays from the base once."""
        started = time.monotonic()
        start_evaluations = self.optimizer.evaluations
        deadline = started + limits.timeout_s
        options = self._validate_decisions(limits)
        decisions = list(self.decisions)

        def describe(assignment: Mapping[str, Any]) -> List[Action]:
            chosen = [
                Action(name=d.id, column=d.id, operation="decision", value=assignment[d.id])
                for d in decisions
                if assignment.get(d.id, 0) != 0
            ]
            return self._fixed_as_actions() + chosen

        def evaluate(assignment: Mapping[str, Any]) -> "_Candidate":
            return self._candidate(self._replay(assignment), assignment, describe(assignment))

        notes: List[str] = []
        best: Optional[_Candidate] = None
        limit_hit = False
        if algorithm == "exhaustive":
            total = 1
            for decision in decisions:
                total *= len(options[decision.id])
            if total > limits.max_evaluations:
                raise ValueError(
                    f"SEARCH_SPACE_LIMIT: {total} candidates exceed the budget of {limits.max_evaluations}; "
                    "restrict the decisions or choose greedy explicitly"
                )
            evaluated = 0
            for combo in product(*(options[d.id] for d in decisions)):
                if evaluated and self._exhausted(limits, start_evaluations, deadline):
                    limit_hit = True
                    break
                evaluated += 1
                candidate = evaluate({d.id: v for d, v in zip(decisions, combo, strict=True)})
                if candidate.feasible and self._better(candidate, best):
                    best = candidate
            if limit_hit:
                notes.append("PARTIAL: search limit reached; best feasible candidate found so far")
                return self._finalize(
                    best,
                    algorithm=algorithm,
                    mode="optimize",
                    status="limit_reached",
                    search_complete=False,
                    optimal=False,
                    started=started,
                    start_evaluations=start_evaluations,
                    notes=notes,
                )
            if best is None:
                notes.append("NO_FEASIBLE_CANDIDATE: the complete space was explored")
                return self._finalize(
                    None,
                    algorithm=algorithm,
                    mode="optimize",
                    status="no_feasible_candidate",
                    search_complete=True,
                    optimal=False,
                    started=started,
                    start_evaluations=start_evaluations,
                    notes=notes,
                )
            return self._finalize(
                best,
                algorithm=algorithm,
                mode="optimize",
                status="completed",
                search_complete=True,
                optimal=True,
                started=started,
                start_evaluations=start_evaluations,
                notes=notes,
            )

        # Greedy coordinate search: heuristic, never proves optimality or infeasibility.
        current_assignment: Dict[str, Any] = {d.id: options[d.id][0] for d in decisions}
        current = evaluate(current_assignment)
        best = current if current.feasible else None
        chosen: set = set()
        for _ in range(max_actions):
            round_best: Optional[_Candidate] = None
            for decision in decisions:
                if decision.id in chosen:
                    continue
                for value in options[decision.id][1:]:
                    if self._exhausted(limits, start_evaluations, deadline):
                        limit_hit = True
                        break
                    trial = dict(current_assignment)
                    trial[decision.id] = value
                    candidate = evaluate(trial)
                    if not candidate.feasible:
                        continue
                    if best is not None and candidate.score <= best.score + 1e-12 * max(1.0, abs(best.score)):
                        continue
                    if self._better(candidate, round_best):
                        round_best = candidate
                if limit_hit:
                    break
            if round_best is None:
                break
            best = round_best
            current_assignment = dict(round_best.assignment)
            chosen = {k for k, v in current_assignment.items() if v != 0}
            if limit_hit:
                break
        notes.append("HEURISTIC: greedy search does not prove optimality or infeasibility")
        if limit_hit:
            notes.append("PARTIAL: search limit reached")
        status = "limit_reached" if limit_hit else ("completed" if best is not None else "no_feasible_candidate")
        return self._finalize(
            best,
            algorithm=algorithm,
            mode="optimize",
            status=status,
            search_complete=False,
            optimal=False,
            started=started,
            start_evaluations=start_evaluations,
            notes=notes,
        )

    @staticmethod
    def _conflicts(action: Action, selected: List[Action]) -> bool:
        """Check whether *action* is an alternative to one already selected.

        Two actions from the same ``alternative_group`` are competing answers
        to a single decision (which percentage to apply to this metric/entity),
        so taking both would compound them past the declared bound.

        Args:
            action: Candidate action.
            selected: Actions already chosen for this scenario.

        Returns:
            True if the candidate must be skipped.
        """
        if action.alternative_group is None:
            return False
        return any(
            chosen.alternative_group == action.alternative_group
            for chosen in selected
        )

    def _solve_greedy(self, max_actions: int, limits: Optional[ExecutionLimits] = None) -> ScenarioResult:
        """Greedy heuristic over legacy actions; never claims optimality or proven infeasibility.

        Each candidate is materialized once and shared by constraints and
        objectives; there is no implicit action-cost penalty.
        """
        limits = limits if limits is not None else ExecutionLimits()
        started = time.monotonic()
        deadline = started + limits.timeout_s
        if self.optimizer is None:
            self.initialize_optimizer()
        start_evaluations = self.optimizer.evaluations
        selected: List[Action] = []
        fixed = self._fixed_as_actions()
        current = self._candidate(self._start_frame(), {}, fixed)
        best: Optional[_Candidate] = current if current.feasible else None
        best_frame_candidate = current
        limit_hit = False

        for _ in range(max_actions):
            round_best: Optional[_Candidate] = None
            round_action: Optional[Action] = None
            for action in self.possible_actions:
                # Skip actions already taken and alternatives to a decision
                # already made, otherwise -30% then -27% compound past the bound.
                if action in selected or self._conflicts(action, selected):
                    continue
                if self._exhausted(limits, start_evaluations, deadline):
                    limit_hit = True
                    break
                tested = self._apply_action(action, best_frame_candidate.frame)
                candidate = self._candidate(
                    tested, {}, fixed + selected + [action], labels=tuple(a.name for a in selected + [action])
                )
                if not candidate.feasible:
                    continue
                if best is not None and candidate.score <= best.score + 1e-12 * max(1.0, abs(best.score)):
                    continue
                if self._better(candidate, round_best):
                    round_best = candidate
                    round_action = action
            if round_best is None:
                break
            selected.append(round_action)
            best = round_best
            best_frame_candidate = round_best
            if limit_hit:
                break
        notes = ["HEURISTIC: greedy search does not prove optimality or infeasibility"]
        if limit_hit:
            notes.append("PARTIAL: search limit reached")
        status = "limit_reached" if limit_hit else ("completed" if best is not None else "no_feasible_candidate")
        return self._finalize(
            best,
            algorithm="greedy",
            mode="optimize",
            status=status,
            search_complete=False,
            optimal=False,
            started=started,
            start_evaluations=start_evaluations,
            notes=notes,
        )

    def _compatible_groups(self) -> List[List[Action]]:
        """Group legacy actions so a combination takes at most one alternative per decision."""
        grouped: Dict[Any, List[Action]] = {}
        for index, action in enumerate(self.possible_actions):
            key = action.alternative_group if action.alternative_group is not None else ("__single__", index)
            grouped.setdefault(key, []).append(action)
        return list(grouped.values())

    @staticmethod
    def _count_combinations(groups: List[List[Action]], max_actions: int) -> int:
        """Number of compatible combinations (including the empty one) with at most ``max_actions`` picks."""
        poly = [1] + [0] * max_actions
        for group in groups:
            nxt = list(poly)
            for k in range(max_actions):
                nxt[k + 1] += poly[k] * len(group)
            poly = nxt
        return sum(poly)

    def _iter_compatible(self, groups: List[List[Action]], max_actions: int):
        """Yield compatible combinations directly (empty first), in stable declared order."""

        def walk(index: int, picked: List[Action]):
            if index == len(groups):
                yield list(picked)
                return
            yield from walk(index + 1, picked)
            if len(picked) < max_actions:
                for action in groups[index]:
                    picked.append(action)
                    yield from walk(index + 1, picked)
                    picked.pop()

        # ``walk`` yields the "skip every group" combination first.
        yield from walk(0, [])

    def _solve_exhaustive(self, max_actions: int, limits: Optional[ExecutionLimits] = None) -> ScenarioResult:
        """Complete search of compatible combinations including the empty one.

        ``optimal=True`` only when the whole space was explored. The space is
        estimated before running; exceeding the budget raises
        ``SEARCH_SPACE_LIMIT`` instead of silently switching algorithm.
        """
        limits = limits if limits is not None else ExecutionLimits()
        started = time.monotonic()
        deadline = started + limits.timeout_s
        if self.optimizer is None:
            self.initialize_optimizer()
        start_evaluations = self.optimizer.evaluations
        groups = self._compatible_groups()
        total = self._count_combinations(groups, max_actions)
        if total > limits.max_evaluations:
            raise ValueError(
                f"SEARCH_SPACE_LIMIT: {total} candidates exceed the budget of {limits.max_evaluations}; "
                "restrict the actions or choose greedy explicitly"
            )
        start = self._start_frame()
        fixed = self._fixed_as_actions()
        best: Optional[_Candidate] = None
        limit_hit = False
        evaluated = 0
        for combo in self._iter_compatible(groups, max_actions):
            if evaluated and self._exhausted(limits, start_evaluations, deadline):
                limit_hit = True
                break
            evaluated += 1
            frame = start
            for action in combo:
                frame = self._apply_action(action, frame)
            candidate = self._candidate(frame, {}, fixed + combo, labels=tuple(a.name for a in combo))
            if candidate.feasible and self._better(candidate, best):
                best = candidate
        if limit_hit:
            return self._finalize(
                best,
                algorithm="exhaustive",
                mode="optimize",
                status="limit_reached",
                search_complete=False,
                optimal=False,
                started=started,
                start_evaluations=start_evaluations,
                notes=["PARTIAL: search limit reached; best feasible candidate found so far"],
            )
        if best is None:
            return self._finalize(
                None,
                algorithm="exhaustive",
                mode="optimize",
                status="no_feasible_candidate",
                search_complete=True,
                optimal=False,
                started=started,
                start_evaluations=start_evaluations,
                notes=["NO_FEASIBLE_CANDIDATE: the complete space was explored"],
            )
        return self._finalize(
            best,
            algorithm="exhaustive",
            mode="optimize",
            status="completed",
            search_complete=True,
            optimal=True,
            started=started,
            start_evaluations=start_evaluations,
            notes=[],
        )

    def _solve_genetic(self, max_actions: int, limits: Optional[ExecutionLimits] = None) -> ScenarioResult:
        """Deprecated alias of the exhaustive search, kept for compatibility."""
        return self._solve_exhaustive(max_actions, limits)


# ===== What-If Tool Implementation =====

class WhatIfTool(AbstractTool):
    """
    What-If Analysis Tool with support for derived metrics and optimization.

    Allows LLM to execute hypothetical scenarios on DataFrames,
    optimize metrics under constraints, and compare results.
    """
    args_schema: Type[BaseModel] = WhatIfInput

    def __init__(self):
        super().__init__(
            name="whatif_scenario",
            description=self._get_description()
        )
        self.scenarios_cache: Dict[str, ScenarioResult] = {}
        self._parent_agent = None  # Reference to PandasAgent

    def _get_description(self) -> str:
        return """
Execute what-if scenario analysis on DataFrames with optimization and derived metrics support.

This tool allows you to:
- Test hypothetical scenarios (e.g., "what if we close region X?")
- Optimize metrics under constraints (e.g., "reduce expenses without revenue dropping >5%")
- Handle derived metrics (e.g., revenue_per_visit, expenses_per_visit)
- Simulate proportional changes (e.g., "what if we increase visits by 20%?")

DERIVED METRICS:
You can define calculated metrics using formulas:
- revenue_per_visit = revenue / visits
- expenses_per_visit = expenses / visits
- profit_margin = (revenue - expenses) / revenue
- cost_per_employee = expenses / headcount

These metrics are automatically recalculated when base columns change.

PROPORTIONAL SCALING:
When you scale a base metric (like 'visits'), you can specify affected columns
that should scale proportionally based on derived metrics.

Example: "What if we increase visits by 20%?"
- visits increases by 20%
- revenue = visits * revenue_per_visit (automatically adjusted)
- expenses = visits * expenses_per_visit (automatically adjusted)

TRIGGER PATTERNS:
- "What if we close region X?" or "What if we close project Y?"
- "What if we exclude department Z?"
- "What if we reduce expenses to Y?"
- "What if we increase visits by Z%?"
- "How can I reduce costs without affecting revenue?"
- "Find the best way to maximize profit"

COMMON SCENARIOS:

1. Simple Impact Analysis:
   "What if we close the North region?" or "What if we close the Belkin project?"
   → Removes entity from the specified column, shows impact on all metrics

2. Constraint Optimization:
   "Reduce expenses to 500k without revenue dropping more than 5%"
   → Finds optimal actions to hit target while respecting constraints

3. Proportional Changes:
   "What if we increase visits by 30%?"
   → Scales visits and adjusts revenue/expenses proportionally

4. Multi-Objective:
   "Maximize profit while keeping headcount above 100"
   → Optimizes multiple goals with constraints

IMPORTANT:
- Always define derived_metrics when dealing with per-unit calculations
- Use scale_proportional actions for scenarios involving rate-based changes
- Constraints are hard limits - scenarios violating them are rejected
- Objectives can have weights (higher = more important)
        """.strip()

    def set_parent_agent(self, agent):
        """Set reference to parent PandasAgent"""
        self._parent_agent = agent

    def get_input_schema(self) -> type[BaseModel]:
        return WhatIfInput

    async def _execute(self, **kwargs) -> ToolResult:
        """Execute what-if analysis - FIXED VERSION"""

        self.logger.debug(
            f"WhatIfTool kwargs keys: {list(kwargs.keys())}"
        )

        # Validate input
        try:
            input_data = WhatIfInput(**kwargs)
            self.logger.info(f"  Input validated: {input_data.scenario_description}")
        except Exception as e:
            self.logger.error(f"  Input validation failed: {str(e)}")
            return ToolResult(
                success=False,
                result={},
                error=f"Invalid input: {str(e)}"
            )

        # Check parent agent
        if not self._parent_agent:
            self.logger.error("  Parent agent not set!")
            return ToolResult(
                success=False,
                result={},
                error="Tool not initialized with parent agent"
            )

        # CRITICAL FIX: Access dataframes correctly
        if not hasattr(self._parent_agent, 'dataframes'):
            return ToolResult(
                success=False,
                result={},
                error="Parent agent missing 'dataframes' attribute"
            )

        self.logger.info(
            f"::  Available DataFrames: {list(self._parent_agent.dataframes.keys())}"
        )

        df = None
        if input_data.df_name:
            df = self._parent_agent.dataframes.get(input_data.df_name)
            if df is None:
                self.logger.error(f"  DataFrame '{input_data.df_name}' not found")
                return ToolResult(
                    success=False,
                    result={},
                    error=f"DataFrame '{input_data.df_name}' not found. Available: {list(self._parent_agent.dataframes.keys())}"
                )
        else:
            # Get first DataFrame
            if self._parent_agent.dataframes:
                df_name = list(self._parent_agent.dataframes.keys())[0]
                df = self._parent_agent.dataframes[df_name]
                self.logger.info(f"  Using first DataFrame: {df_name}")
            else:
                self.logger.error("  No DataFrames loaded!")
                return ToolResult(
                    success=False,
                    result={},
                    error="No DataFrames loaded"
                )

        if df is None or df.empty:
            self.logger.error("  DataFrame is None or empty")
            return ToolResult(
                success=False,
                result={},
                error="DataFrame is empty"
            )

        self.logger.info(f"  DataFrame shape: {df.shape}, columns: {list(df.columns)[:5]}...")

        try:
            # Build DSL
            dsl = WhatIfDSL(df, name=input_data.scenario_description)

            # Register derived metrics
            for derived in input_data.derived_metrics:
                dsl.register_derived_metric(derived.name, derived.formula, derived.description or "")
            self.logger.info(f"  Registered {len(input_data.derived_metrics)} derived metrics")

            # Initialize optimizer
            dsl.initialize_optimizer()
            self.logger.info("  Optimizer initialized")

            # Configure objectives
            for obj in input_data.objectives:
                obj_type = obj.type.lower()
                if obj_type == "minimize":
                    dsl.minimize(obj.metric, weight=obj.weight)
                elif obj_type == "maximize":
                    dsl.maximize(obj.metric, weight=obj.weight)
                elif obj_type == "target":
                    dsl.target(obj.metric, obj.target_value, weight=obj.weight)
            self.logger.info(f"  Configured {len(input_data.objectives)} objectives")

            # Configure constraints
            for constraint in input_data.constraints:
                const_type = constraint.type.lower()
                if const_type == "max_change":
                    dsl.constrain_change(constraint.metric, constraint.value, scope=constraint.scope)
                elif const_type == "min_value":
                    dsl.constrain_min(constraint.metric, constraint.value, scope=constraint.scope)
                elif const_type == "max_value":
                    dsl.constrain_max(constraint.metric, constraint.value, scope=constraint.scope)
                elif const_type == "ratio":
                    dsl.constrain_ratio(
                        constraint.metric,
                        constraint.reference_metric,
                        constraint.value,
                        scope=constraint.scope,
                    )
            self.logger.info(f"  Configured {len(input_data.constraints)} constraints")

            # Configure possible actions
            for action in input_data.possible_actions:
                action_type = action.type.lower()

                if action_type == "close_region":
                    regions = action.parameters.get("regions")
                    dsl.can_close_regions(regions)

                elif action_type == "exclude_values":
                    column = action.parameters.get("column", action.target)
                    values = action.parameters.get("values")
                    dsl.can_exclude_values(column, values)

                elif action_type == "adjust_metric":
                    dsl.can_adjust_metric(
                        metric=action.target,
                        min_pct=action.parameters.get("min_pct", -50),
                        max_pct=action.parameters.get("max_pct", 50),
                        group_by=action.parameters.get("group_by", action.parameters.get("by_region") and "region" or None)
                    )

                elif action_type == "scale_proportional":
                    dsl.can_scale_proportional(
                        base_column=action.target,
                        affected_columns=action.parameters.get("affected_columns", []),
                        min_pct=action.parameters.get("min_pct", -50),
                        max_pct=action.parameters.get("max_pct", 100),
                        group_by=action.parameters.get("group_by", action.parameters.get("by_region") and "region" or None)
                    )

                elif action_type == "scale_entity":
                    # For "What if Belkin is reduced to 50%?"
                    dsl.can_scale_entity(
                        entity_column=action.parameters.get("entity_column", action.target),
                        target_columns=action.parameters.get("target_columns", ["Revenue", "Expenses"]),
                        entities=action.parameters.get("entities"),
                        min_pct=action.parameters.get("min_pct", -100),
                        max_pct=action.parameters.get("max_pct", 0)
                    )
            self.logger.info(f"  Configured {len(input_data.possible_actions)} possible actions")

            # Solve scenario
            self.logger.info(f"  Solving with {input_data.algorithm} algorithm...")
            result = dsl.solve(
                max_actions=input_data.max_actions,
                algorithm=input_data.algorithm
            )
            self.logger.info(f"  Solved! {len(result.actions)} actions applied")

            # Cache result
            scenario_id = f"scenario_{len(self.scenarios_cache) + 1}"
            self.scenarios_cache[scenario_id] = result

            # Prepare result
            comparison = result.compare()

            # create the comparison table:
            comparison_table = self._create_comparison_table(result)
            # Build response - CRITICAL: Always return ToolResult with result field
            response_data = {
                "scenario_id": scenario_id,
                "scenario_name": input_data.scenario_description,
                "visualization": result.visualize(),
                "actions_count": len(result.actions),
                "metrics_changed": list(comparison['metrics'].keys()),
                "comparison": comparison,
                "comparison_table": comparison_table,
                "actions_applied": [
                    {
                        "action": a.name,
                        "description": self._describe_action(a),
                        "cost": a.cost
                    }
                    for a in result.actions
                ],
                "summary": f"{len(result.actions)} actions applied",
                "baseline_summary": self._summarize_df(result.base_df),
                "scenario_summary": self._summarize_df(result.result_df),
                "verdict": self._generate_veredict(result)
            }

            return ToolResult(
                success=True,
                result=response_data
            )

        except Exception as e:
            self.logger.error(
                f"Error executing scenario: {e} :\n{traceback.format_exc()}"
            )
            return ToolResult(
                success=False,
                result={},
                error=f"Execution error: {str(e)}",
                metadata={"traceback": traceback.format_exc()}
            )

    def _create_comparison_table(self, result: ScenarioResult) -> str:
        """Create comparison table in markdown format"""
        comparison = result.compare()

        lines = [
            "| Metric | Baseline | Scenario | Change | % Change |",
            "|--------|----------|----------|--------|----------|"
        ]

        for metric, data in comparison['metrics'].items():
            baseline = data['value'] - data['change']
            scenario = data['value']
            change = data['change']
            pct = data['pct_change']

            lines.append(
                f"| {metric} | {baseline:,.2f} | {scenario:,.2f} | "
                f"{change:+,.2f} | {pct:+.2f}% |"
            )

        return "\n".join(lines)

    def _describe_action(self, action: Action) -> str:
        """Generate readable description of an action"""
        if action.operation == "exclude":
            return f"Close/Remove {action.value} from {action.column}"
        elif action.operation == "scale":
            pct = (action.value - 1) * 100
            return f"Adjust {action.column} by {pct:+.1f}%"
        elif action.operation == "scale_group":
            group = action.value['group_val']
            pct = (action.value['scale'] - 1) * 100
            return f"Adjust {action.column} in {group} by {pct:+.1f}%"
        elif action.operation in ["scale_proportional", "scale_proportional_group"]:
            pct = (action.value['scale'] - 1) * 100
            if 'group_val' in action.value:
                group = action.value['group_val']
                affected = ", ".join(action.value['affected'])
                return f"Scale {action.column} by {pct:+.1f}% in {group} (affects: {affected})"
            else:
                affected = ", ".join(action.value['affected'])
                return f"Scale {action.column} by {pct:+.1f}% (affects: {affected})"
        elif action.operation == "scale_by_value":
            entity = action.value['filter_value']
            pct = (action.value['scale'] - 1) * 100
            affected = ", ".join(action.value.get('affected_columns', []))
            if affected:
                return f"Scale {entity} by {pct:+.1f}% (affects: {affected})"
            return f"Scale {entity} by {pct:+.1f}%"
        return action.name

    def _generate_veredict(self, result: ScenarioResult) -> str:
        """Generate verdict about the scenario"""
        comparison = result.compare()

        verdicts = []

        # Analyze significant changes
        for metric, data in comparison['metrics'].items():
            pct = data['pct_change']
            if abs(pct) > 10:
                direction = "increased" if pct > 0 else "decreased"
                verdicts.append(
                    f"⚠️  {metric} {direction} by {abs(pct):.1f}%"
                )

        if not verdicts:
            verdicts.append("✅ Minor changes, scenario is viable")

        return " | ".join(verdicts)

    def _summarize_df(self, df: pd.DataFrame) -> Dict:
        """Resume un DataFrame"""
        summary = {
            "row_count": len(df),
            "metrics": {}
        }

        for col in df.columns:
            if pd.api.types.is_numeric_dtype(df[col]):
                summary["metrics"][col] = {
                    "sum": float(df[col].sum()),
                    "mean": float(df[col].mean()),
                    "min": float(df[col].min()),
                    "max": float(df[col].max())
                }

        return summary


# ===== System Prompt for LLM =====

WHATIF_SYSTEM_PROMPT = """
## What-If Scenario Analysis

You have access to a `whatif_scenario` tool for analyzing hypothetical scenarios on Datasets.

**When to use it:**
- User asks "what if..." questions
- User wants to understand impact of changes
- User needs to optimize metrics under constraints
- User asks how to achieve a goal (e.g., "how can I reduce X without affecting Y?")

**Trigger patterns:**
- "What if we [action]?"
- "What happens if [condition]?"
- "How can I [objective] without [constraint]?"
- "What's the impact of [action]?"
- "Show me a scenario where [condition]"
- "Find the best way to [objective]"

**Example Usage:**

User: "What if we close the North region?"
→ Tool call:
{
  "scenario_description": "close_north_region",
  "objectives": [],
  "constraints": [],
  "possible_actions": [
    {
      "type": "close_region",
      "target": "North",
      "parameters": {"regions": ["North"]}
    }
  ],
  "derived_metrics": [],
  "max_actions": 1
}

User: "What if we increase visits by 30%? How does that affect revenue and expenses?"
→ Tool call:
{
  "scenario_description": "increase_visits_30pct",
  "objectives": [],
  "constraints": [],
  "possible_actions": [
    {
      "type": "scale_proportional",
      "target": "visits",
      "parameters": {
        "min_pct": 30,
        "max_pct": 30,
        "affected_columns": ["revenue", "expenses"],
        "by_region": false
      }
    }
  ],
  "derived_metrics": [
    {"name": "revenue_per_visit", "formula": "revenue / visits"},
    {"name": "expenses_per_visit", "formula": "expenses / visits"}
  ],
  "max_actions": 1
}

User: "How can I reduce expenses to 500k without revenue dropping more than 5%?"
→ Tool call:
{
  "scenario_description": "reduce_expenses_preserve_revenue",
  "objectives": [
    {"type": "target", "metric": "expenses", "target_value": 500000, "weight": 2.0}
  ],
  "constraints": [
    {"type": "max_change", "metric": "revenue", "value": 5.0}
  ],
  "possible_actions": [
    {
      "type": "close_region",
      "target": "regions",
      "parameters": {}
    },
    {
      "type": "adjust_metric",
      "target": "expenses",
      "parameters": {"min_pct": -40, "max_pct": 0, "by_region": true}
    }
  ],
  "derived_metrics": [],
  "max_actions": 3,
  "algorithm": "greedy"
}

**After executing:**
1. Present the comparison table clearly
2. Explain the actions taken
3. Highlight significant changes
4. Note if constraints were satisfied
5. Offer to explore alternative scenarios

**IMPORTANT - Entity Scaling:**

User: "What if we reduce Belkin to 50%?" or "What if Project Belkin is reduced by 50%?"
→ Tool call:
{
  "scenario_description": "reduce_belkin_50pct",
  "objectives": [],
  "constraints": [],
  "possible_actions": [
    {
      "type": "scale_entity",
      "target": "Project",
      "parameters": {
        "entity_column": "Project",
        "entities": ["Belkin"],
        "target_columns": ["Revenue", "Expenses"],
        "min_pct": -50,
        "max_pct": -50
      }
    }
  ],
  "derived_metrics": [],
  "max_actions": 1
}

This scales ONLY the specified entity's values, not the entire column.
"""

# ===== Integration Helper for PandasAgent =====

def integrate_whatif_tool(agent) -> WhatIfTool:
    """
    Integrate WhatIfTool into an existing PandasAgent.

    Args:
        agent: Instance of PandasAgent

    Returns:
        The WhatIfTool instance (for reference)
    """
    # Create and register the tool
    whatif_tool = WhatIfTool()
    whatif_tool.set_parent_agent(agent)
    agent.tool_manager.register_tool(whatif_tool)

    # Add system prompt enhancement
    current_prompt = agent.system_prompt_template or ""
    if "What-If Scenario Analysis" not in current_prompt:
        agent.system_prompt_template = current_prompt + "\n\n" + WHATIF_SYSTEM_PROMPT

    return whatif_tool
