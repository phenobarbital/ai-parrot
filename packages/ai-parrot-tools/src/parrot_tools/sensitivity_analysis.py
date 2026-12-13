"""
SensitivityAnalysisTool — One-at-a-time sensitivity analysis.

Determines which input variables have the greatest impact on a target metric.
Generates tornado-style rankings and elasticity coefficients.
"""
import math
from typing import Dict, List, Literal, Optional, Type

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from .abstract import AbstractTool, ToolResult
from .whatif import DerivedMetric, MetricsCalculator


class SensitivityAnalysisInput(BaseModel):
    """Input schema for SensitivityAnalysisTool."""

    df_name: str = Field(description="Name or alias of the dataset")
    target_metric: str = Field(
        description="Target column or derived metric to analyze"
    )
    input_variables: Optional[List[str]] = Field(
        default=None,
        description="Columns to vary. If None, uses all numeric columns except target",
    )
    variation_range: float = Field(
        default=20.0,
        description="Percentage variation to test (e.g., 20 means +/-20%)",
    )
    derived_metrics: List[DerivedMetric] = Field(
        default_factory=list,
        description="Formulas for computed metrics",
    )
    method: str = Field(
        default="one_at_a_time",
        description="Method: 'one_at_a_time' (tornado) or 'all_at_once' (spider)",
    )
    variations: Optional[Dict[str, List[float]]] = Field(
        default=None,
        description="Explicit per-variable variations; percentages by default",
    )
    variation_mode: Literal["percent", "absolute"] = Field(
        default="percent",
        description="Interpret explicit variations as percentages or absolute total deltas",
    )

    @model_validator(mode="after")
    def _validate_variations(self) -> "SensitivityAnalysisInput":
        """Reject non-finite, empty and unsupported sensitivity inputs."""
        if not math.isfinite(self.variation_range) or self.variation_range < 0:
            raise ValueError("variation_range must be a non-negative finite value")
        if self.method not in {"one_at_a_time", "all_at_once"}:
            raise ValueError("method must be 'one_at_a_time' or 'all_at_once'")
        for variable, values in (self.variations or {}).items():
            if not variable or not values:
                raise ValueError("explicit variations require a variable and at least one value")
            if any(not math.isfinite(value) for value in values):
                raise ValueError("variations must be finite")
        return self


class SensitivityAnalysisTool(AbstractTool):
    """Analyze which variables have the greatest impact on a target metric.

    Performs one-at-a-time sensitivity analysis: varies each input variable
    by +/-N% while holding others constant, measures impact on the target
    metric, and ranks variables by absolute impact.
    """

    args_schema: Type[BaseModel] = SensitivityAnalysisInput

    def __init__(self, **kwargs):
        super().__init__(
            name="sensitivity_analysis",
            description=(
                "Analyze which variables have the greatest impact on a target metric. "
                "Varies each input by +/-N% and ranks by impact and elasticity."
            ),
            **kwargs,
        )
        self._parent_agent = None

    def _get_dataframe(self, df_name: str) -> pd.DataFrame:
        """Resolve DataFrame from parent agent."""
        if self._parent_agent and hasattr(self._parent_agent, "dataframes"):
            df = self._parent_agent.dataframes.get(df_name)
            if df is not None:
                return df
        raise ValueError(f"Dataset '{df_name}' not found")

    @staticmethod
    def _apply_variation(df: pd.DataFrame, variable: str, variation: float, mode: str) -> pd.DataFrame:
        """Return an independent varied frame, including absolute changes from a zero base."""
        varied = df.copy()
        if mode == "percent":
            varied[variable] = varied[variable] * (1.0 + variation / 100.0)
        else:
            if len(varied) == 0:
                raise ValueError("cannot apply an absolute total variation to an empty dataframe")
            varied[variable] = varied[variable].astype(float) + variation / len(varied)
        return varied

    @classmethod
    def _evaluate_variations(
        cls,
        df: pd.DataFrame,
        calculator: MetricsCalculator,
        target_metric: str,
        variations: Dict[str, List[float]],
        mode: str,
    ) -> tuple[float, List[Dict[str, float | str | List[Dict[str, float]]]]]:
        """Evaluate every explicit point from the same snapshot and return tornado ranking."""
        base_value = calculator.get_base_value(df, target_metric)
        results: List[Dict[str, float | str | List[Dict[str, float]]]] = []
        for variable, points in variations.items():
            if variable not in df.columns or not pd.api.types.is_numeric_dtype(df[variable]):
                raise ValueError(f"Variable column '{variable}' is missing or non-numeric")
            evaluated: List[Dict[str, float]] = []
            for point in points:
                varied = cls._apply_variation(df, variable, point, mode)
                value = calculator.get_base_value(varied, target_metric)
                if not math.isfinite(value):
                    raise ValueError(f"Variation for '{variable}' produced an invalid metric")
                evaluated.append({"variation": float(point), "value": value, "impact": value - base_value})
            impacts = [item["impact"] for item in evaluated]
            low_impact = min(impacts)
            high_impact = max(impacts)
            results.append(
                {
                    "variable": variable,
                    "low_impact": low_impact,
                    "high_impact": high_impact,
                    "range": high_impact - low_impact,
                    "elasticity": 0.0,
                    "points": evaluated,
                }
            )
        results.sort(key=lambda result: float(result["range"]), reverse=True)
        return base_value, results

    async def _execute(self, **kwargs) -> ToolResult:
        """Execute sensitivity analysis."""
        try:
            input_data = SensitivityAnalysisInput(**kwargs)
        except Exception as e:
            return ToolResult(success=False, result={}, error=f"Invalid input: {e}")

        try:
            df = self._get_dataframe(input_data.df_name)
        except ValueError as e:
            return ToolResult(success=False, result={}, error=str(e))

        # Setup calculator
        calculator = MetricsCalculator()
        for dm in input_data.derived_metrics:
            calculator.register_metric(dm.name, dm.formula, dm.description or "")

        # Calculate base value
        try:
            base_value = calculator.get_base_value(df, input_data.target_metric)
        except Exception as e:
            return ToolResult(
                success=False, result={},
                error=f"Cannot calculate target metric '{input_data.target_metric}': {e}",
            )

        if input_data.variations is not None:
            try:
                base_value, results = self._evaluate_variations(
                    df,
                    calculator,
                    input_data.target_metric,
                    input_data.variations,
                    input_data.variation_mode,
                )
            except ValueError as exc:
                return ToolResult(success=False, result={}, error=str(exc))
            return ToolResult(
                success=True,
                result={"target_metric": input_data.target_metric, "base_value": base_value, "ranking": results},
                metadata={"results": results, "base_value": base_value, "variation_mode": input_data.variation_mode},
            )

        # Determine variables to analyze
        variables = input_data.input_variables
        if variables is None:
            variables = [
                c
                for c in df.select_dtypes(include="number").columns
                if c != input_data.target_metric
            ]

        if not variables:
            return ToolResult(
                success=False, result={},
                error="No numeric input variables found to analyze",
            )

        variation = input_data.variation_range / 100.0
        results = []

        for var in variables:
            if var not in df.columns:
                continue
            if not pd.api.types.is_numeric_dtype(df[var]):
                continue

            base_var_sum = df[var].sum()

            impacts = {}
            for direction, factor in [("low", 1 - variation), ("high", 1 + variation)]:
                df_mod = df.copy()
                df_mod[var] = df_mod[var] * factor
                new_value = calculator.get_base_value(df_mod, input_data.target_metric)
                impacts[direction] = new_value - base_value

            abs_range = abs(impacts["high"] - impacts["low"])

            # Elasticity = (% change in output) / (% change in input)
            if base_value != 0 and base_var_sum != 0:
                pct_output = (impacts["high"] - impacts["low"]) / abs(base_value)
                pct_input = 2 * variation  # from -var to +var
                elasticity = pct_output / pct_input if pct_input != 0 else 0.0
            else:
                elasticity = 0.0

            results.append({
                "variable": var,
                "low_impact": impacts["low"],
                "high_impact": impacts["high"],
                "range": abs_range,
                "elasticity": elasticity,
            })

        # Sort by absolute range (descending)
        results.sort(key=lambda r: r["range"], reverse=True)

        # Format output
        lines = [
            f"Sensitivity Analysis for '{input_data.target_metric}' "
            f"(+/-{input_data.variation_range}% variation):",
            f"Base value: {base_value:,.2f}",
            "",
            "| Variable | -{0}% Impact | +{0}% Impact | Range | Elasticity |".format(
                int(input_data.variation_range)
            ),
            "|----------|-------------|-------------|-------|------------|",
        ]

        for r in results:
            lines.append(
                f"| {r['variable']} | {r['low_impact']:+,.0f} | "
                f"{r['high_impact']:+,.0f} | {r['range']:,.0f} | "
                f"{r['elasticity']:.2f} |"
            )

        if results:
            lines.append("")
            lines.append(
                f"Top driver: '{results[0]['variable']}' has the highest "
                f"impact on {input_data.target_metric}."
            )

        return ToolResult(
            success=True,
            result="\n".join(lines),
            metadata={"results": results, "base_value": base_value},
        )
