"""
What-If Scenario Analysis Tool for AI-Parrot
Supports derived metrics, constraints, and optimization
"""
from typing import Dict, List, Optional, Set, Tuple, Type, Any, Annotated
from itertools import combinations
from dataclasses import dataclass
from enum import Enum
import ast
import math
import operator
import traceback
import json
from pydantic import BaseModel, Field, BeforeValidator, ValidationError
import pandas as pd
import numpy as np
from .abstract import AbstractTool, ToolResult
from parrot_tools.whatif_models import (
    MetricDefinition,
    PythonTransformRef,
    RowFilter,
    ScenarioAction,
    ScenarioSummary,
)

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


@dataclass
class Constraint:
    """Defines a constraint"""
    metric: str
    type: ConstraintType
    value: float
    reference_metric: Optional[str] = None  # For ratio constraints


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
    """Internal result with base_df, result_df, actions and a cached ScenarioSummary."""
    scenario_name: str
    base_df: pd.DataFrame
    result_df: pd.DataFrame
    actions: List[Action]
    optimizer: 'ScenarioOptimizer'
    calculator: 'MetricsCalculator'
    projection_df: Optional[pd.DataFrame] = None
    summary_cache: Optional[ScenarioSummary] = None
    _metrics_cache: Optional[Dict[str, Dict]] = None

    def compare(self) -> Dict:
        """Return the legacy comparison shape plus status from the cached evaluation.

        The metrics mapping is computed once and cached on the result; repeated
        calls (table, verdict, visualization) never trigger another calculation.
        """
        metrics = self._metrics_cache
        if metrics is None:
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
        constraints: List[Constraint]
    ) -> Tuple[bool, List[str]]:
        """Check if scenario meets constraints"""
        violations = []
        scenario_metrics = self.evaluate_scenario(df)

        for constraint in constraints:
            metric_data = scenario_metrics.get(constraint.metric)
            if not metric_data:
                continue

            if constraint.type == ConstraintType.MAX_CHANGE:
                if abs(metric_data['pct_change']) > constraint.value:
                    violations.append(
                        f"{constraint.metric} changed by {metric_data['pct_change']:.2f}%, "
                        f"exceeds limit of {constraint.value}%"
                    )

            elif constraint.type == ConstraintType.MIN_VALUE:
                if metric_data['value'] < constraint.value:
                    violations.append(
                        f"{constraint.metric} = {metric_data['value']:.2f}, "
                        f"below minimum of {constraint.value}"
                    )

            elif constraint.type == ConstraintType.MAX_VALUE:
                if metric_data['value'] > constraint.value:
                    violations.append(
                        f"{constraint.metric} = {metric_data['value']:.2f}, "
                        f"exceeds maximum of {constraint.value}"
                    )

            elif constraint.type == ConstraintType.RATIO:
                if constraint.reference_metric:
                    ref_data = scenario_metrics.get(constraint.reference_metric)
                    if ref_data and ref_data['value'] != 0:
                        ratio = metric_data['value'] / ref_data['value']
                        if ratio > constraint.value:
                            violations.append(
                                f"Ratio {constraint.metric}/{constraint.reference_metric} = {ratio:.2f}, "
                                f"exceeds {constraint.value}"
                            )

        return len(violations) == 0, violations

    def objective_function(
        self,
        df: pd.DataFrame,
        objectives: List[Objective]
    ) -> float:
        """Calculate objective function value"""
        scenario_metrics = self.evaluate_scenario(df)
        total_score = 0.0

        for obj in objectives:
            metric_data = scenario_metrics.get(obj.metric)
            if not metric_data:
                continue

            value = metric_data['value']
            score = 0

            if obj.type == ObjectiveType.MINIMIZE:
                score = -value  # Negative because we minimize
            elif obj.type == ObjectiveType.MAXIMIZE:
                score = value
            elif obj.type == ObjectiveType.TARGET:
                score = -abs(value - obj.target_value)  # Penalize deviation

            total_score += score * obj.weight

        return total_score


# ===== What-If DSL =====

class WhatIfDSL:
    """Domain Specific Language for What-If analysis with optimization"""

    def __init__(self, df: pd.DataFrame, name: str = "scenario"):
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

    def constrain_change(self, metric: str, max_pct: float) -> 'WhatIfDSL':
        """Constraint: metric cannot change more than X%"""
        self.constraints.append(
            Constraint(metric=metric, type=ConstraintType.MAX_CHANGE, value=max_pct)
        )
        return self

    def constrain_min(self, metric: str, min_value: float) -> 'WhatIfDSL':
        """Constraint: metric must stay above X"""
        self.constraints.append(
            Constraint(metric=metric, type=ConstraintType.MIN_VALUE, value=min_value)
        )
        return self

    def constrain_max(self, metric: str, max_value: float) -> 'WhatIfDSL':
        """Constraint: metric must stay below X"""
        self.constraints.append(
            Constraint(metric=metric, type=ConstraintType.MAX_VALUE, value=max_value)
        )
        return self

    def constrain_ratio(self, metric: str, reference: str, max_ratio: float) -> 'WhatIfDSL':
        """Constraint: ratio between two metrics"""
        self.constraints.append(
            Constraint(
                metric=metric,
                type=ConstraintType.RATIO,
                value=max_ratio,
                reference_metric=reference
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

    # ===== Apply Actions =====

    def _apply_action(self, action: Action, df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        """Apply an action to the dataframe"""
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
        algorithm: str = "greedy"
    ) -> ScenarioResult:
        """
        Find best combination of actions that meets constraints.

        Args:
            max_actions: Maximum number of actions to take
            algorithm: 'greedy' or 'genetic'
        """

        if algorithm == "greedy":
            return self._solve_greedy(max_actions)
        elif algorithm == "genetic":
            return self._solve_genetic(max_actions)
        else:
            raise ValueError(f"Unknown algorithm: {algorithm}")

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

    def _solve_greedy(self, max_actions: int) -> ScenarioResult:
        """Greedy algorithm: evaluate actions one by one"""
        # SPECIAL CASE: If no objectives, just apply actions directly
        if len(self.objectives) == 0 and len(self.constraints) == 0:
            selected_actions = []
            current_df = self.df.copy()

            for action in self.possible_actions:
                if len(selected_actions) >= max_actions:
                    break
                # Never stack two alternatives for the same decision.
                if self._conflicts(action, selected_actions):
                    continue
                test_df = self._apply_action(action, current_df)
                if not test_df.empty:
                    selected_actions.append(action)
                    current_df = test_df

            self.applied_actions = selected_actions
            return ScenarioResult(
                scenario_name=self.name,
                base_df=self.base_df,
                result_df=current_df,
                actions=selected_actions,
                optimizer=self.optimizer,
                calculator=self.calculator
            )
        best_df = self.df.copy()
        best_score = self.optimizer.objective_function(best_df, self.objectives)
        selected_actions = []

        for _ in range(max_actions):
            best_action = None
            best_action_score = best_score
            best_action_df = None

            # Try each possible action
            for action in self.possible_actions:
                if action in selected_actions:
                    continue

                # Skip alternatives to a decision already made, otherwise the
                # optimizer stacks e.g. -30% and -27% on the same group and
                # lands at -48.7%, outside the range the caller declared.
                if self._conflicts(action, selected_actions):
                    continue

                # Apply action
                test_df = self._apply_action(action, best_df)

                # Check constraints
                valid, violations = self.optimizer.check_constraints(
                    test_df, self.constraints
                )

                if not valid:
                    continue

                # Calculate score
                score = self.optimizer.objective_function(test_df, self.objectives)
                score -= action.cost * 10  # Penalize by action cost

                if score > best_action_score:
                    best_action = action
                    best_action_score = score
                    best_action_df = test_df

            # If we found an improvement, apply it
            if best_action:
                selected_actions.append(best_action)
                best_df = best_action_df
                best_score = best_action_score
            else:
                break  # No more improvements possible

        self.applied_actions = selected_actions
        return ScenarioResult(
            scenario_name=self.name,
            base_df=self.base_df,
            result_df=best_df,
            actions=selected_actions,
            optimizer=self.optimizer,
            calculator=self.calculator
        )

    def _solve_genetic(self, max_actions: int) -> ScenarioResult:
        """Genetic algorithm to explore solution space"""
        best_score = float('-inf')
        best_actions = []
        best_df = self.df.copy()

        # Explore combinations of actions
        for r in range(1, min(max_actions + 1, len(self.possible_actions) + 1)):
            for action_combo in combinations(self.possible_actions, r):
                # A combination may hold at most one alternative per decision,
                # otherwise its members compound past their declared bounds.
                groups = [
                    a.alternative_group
                    for a in action_combo
                    if a.alternative_group is not None
                ]
                if len(groups) != len(set(groups)):
                    continue

                # Apply combination of actions
                test_df = self.base_df.copy()
                for action in action_combo:
                    test_df = self._apply_action(action, test_df)

                # Check constraints
                valid, violations = self.optimizer.check_constraints(
                    test_df, self.constraints
                )

                if not valid:
                    continue

                # Calculate score
                score = self.optimizer.objective_function(test_df, self.objectives)
                score -= sum(a.cost for a in action_combo) * 10

                if score > best_score:
                    best_score = score
                    best_actions = list(action_combo)
                    best_df = test_df

        self.applied_actions = best_actions
        return ScenarioResult(
            scenario_name=self.name,
            base_df=self.base_df,
            result_df=best_df,
            actions=best_actions,
            optimizer=self.optimizer,
            calculator=self.calculator
        )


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
                    dsl.constrain_change(constraint.metric, constraint.value)
                elif const_type == "min_value":
                    dsl.constrain_min(constraint.metric, constraint.value)
                elif const_type == "max_value":
                    dsl.constrain_max(constraint.metric, constraint.value)
                elif const_type == "ratio":
                    dsl.constrain_ratio(constraint.metric, constraint.reference_metric, constraint.value)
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
