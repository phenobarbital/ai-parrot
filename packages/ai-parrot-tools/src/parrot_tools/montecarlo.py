"""
MonteCarloSimulationTool — Stochastic simulation with distributions.

Runs N simulations to provide probability distributions of outcomes
instead of single-point estimates.
"""
import math
import secrets
from typing import Dict, List, Literal, Optional, Type

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from .abstract import AbstractTool, ToolResult
from .whatif import DerivedMetric, MetricsCalculator


class VariableDistribution(BaseModel):
    """Distribution specification for a variable."""

    column: Optional[str] = Field(default=None, description="Column name to vary")
    variable_id: Optional[str] = Field(
        default=None,
        description="Scenario binding variable; mutually exclusive with a dataframe column",
    )
    distribution: str = Field(
        default="normal",
        description="Distribution: 'normal', 'uniform', 'triangular', 'lognormal'",
    )
    params: Dict[str, float] = Field(
        description=(
            "Distribution params: normal={mean_pct, std_pct}, "
            "uniform={min_pct, max_pct}, "
            "triangular={min_pct, mode_pct, max_pct}, "
            "lognormal={mean_pct, std_pct}"
        )
    )
    sampling_mode: Literal["multiplier", "value"] = Field(
        default="multiplier",
        description="Sample a percentage multiplier (legacy) or an absolute value",
    )
    lower_bound: Optional[float] = Field(default=None, description="Optional inclusive domain lower bound")
    upper_bound: Optional[float] = Field(default=None, description="Optional inclusive domain upper bound")

    @model_validator(mode="after")
    def _validate_distribution(self) -> "VariableDistribution":
        """Reject malformed distributions and domains before sampling."""
        if bool(self.column) == bool(self.variable_id):
            raise ValueError("exactly one of column or variable_id is required")
        if self.distribution.lower() not in {"normal", "uniform", "triangular", "lognormal"}:
            raise ValueError(f"Unknown distribution: {self.distribution}")
        if self.lower_bound is not None and not math.isfinite(self.lower_bound):
            raise ValueError("lower_bound must be finite")
        if self.upper_bound is not None and not math.isfinite(self.upper_bound):
            raise ValueError("upper_bound must be finite")
        if self.lower_bound is not None and self.upper_bound is not None and self.lower_bound > self.upper_bound:
            raise ValueError("lower_bound must not exceed upper_bound")
        if any(not math.isfinite(value) for value in self.params.values()):
            raise ValueError("distribution parameters must be finite")

        suffix = "_pct" if self.sampling_mode == "multiplier" else ""
        dist = self.distribution.lower()
        if dist == "normal" and self.params.get(f"std{suffix}", 10.0) < 0:
            raise ValueError("normal standard deviation must be non-negative")
        if dist == "uniform":
            minimum = self.params.get(f"min{suffix}", -20.0)
            maximum = self.params.get(f"max{suffix}", 20.0)
            if minimum > maximum:
                raise ValueError("uniform minimum must not exceed maximum")
        if dist == "triangular":
            minimum = self.params.get(f"min{suffix}", -20.0)
            mode = self.params.get(f"mode{suffix}", 0.0)
            maximum = self.params.get(f"max{suffix}", 20.0)
            if not minimum <= mode <= maximum:
                raise ValueError("triangular parameters must satisfy min <= mode <= max")
        if dist == "lognormal":
            if self.params.get(f"std{suffix}", 10.0) < 0:
                raise ValueError("lognormal standard deviation must be non-negative")
            if self.sampling_mode == "multiplier" and self.params.get("mean_pct", 0.0) <= -100:
                raise ValueError("lognormal mean_pct must be greater than -100")
        return self


class MonteCarloInput(BaseModel):
    """Input schema for MonteCarloSimulationTool."""

    df_name: str = Field(description="Name or alias of the dataset")
    target_metrics: List[str] = Field(
        description="Metrics to measure (columns or derived)"
    )
    variables: List[VariableDistribution] = Field(
        description="Variables to randomize"
    )
    n_simulations: int = Field(
        default=10000, description="Number of simulations (1000-100000)"
    )
    derived_metrics: List[DerivedMetric] = Field(default_factory=list)
    confidence_levels: List[float] = Field(
        default=[0.05, 0.25, 0.50, 0.75, 0.95],
        description="Percentiles to report",
    )
    seed: Optional[int] = Field(default=None, ge=0, description="Reproducible random seed")
    constraint_limits: Dict[str, float] = Field(
        default_factory=dict,
        description="Optional maximum value per target metric for empirical violation probabilities",
    )

    @model_validator(mode="after")
    def _validate_percentiles(self) -> "MonteCarloInput":
        """Require ordered, unique probability levels and finite limits."""
        if not self.confidence_levels:
            raise ValueError("confidence_levels must not be empty")
        if any(not math.isfinite(level) or level < 0 or level > 1 for level in self.confidence_levels):
            raise ValueError("confidence_levels must be finite values between 0 and 1")
        if len(set(self.confidence_levels)) != len(self.confidence_levels):
            raise ValueError("confidence_levels must be unique")
        if any(not math.isfinite(limit) for limit in self.constraint_limits.values()):
            raise ValueError("constraint limits must be finite")
        return self


MAX_SIMULATIONS = 100000
MIN_SIMULATIONS = 100

# shortcut: distributions remain independent; expand only after an explicit
# correlated-distribution contract with deterministic acceptance oracles is approved (spec §7).


class MonteCarloSimulationTool(AbstractTool):
    """Run Monte Carlo simulations to provide probability distributions of outcomes.

    Answers questions like 'what is the range of possible EBITDA values if
    kiosks vary between 800-1200?' with confidence intervals.
    """

    args_schema: Type[BaseModel] = MonteCarloInput

    def __init__(self, **kwargs):
        super().__init__(
            name="montecarlo",
            description=(
                "Run Monte Carlo stochastic simulations to provide probability "
                "distributions and confidence intervals for target metrics."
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
    def _sample_multiplier(
        rng: np.random.Generator, var: VariableDistribution
    ) -> float:
        """Sample a single multiplier from the variable's distribution."""
        params = var.params
        dist = var.distribution.lower()

        if dist == "normal":
            mean_pct = params.get("mean_pct", 0)
            std_pct = params.get("std_pct", 10)
            return 1.0 + rng.normal(mean_pct, std_pct) / 100.0
        elif dist == "uniform":
            min_pct = params.get("min_pct", -20)
            max_pct = params.get("max_pct", 20)
            return 1.0 + rng.uniform(min_pct, max_pct) / 100.0
        elif dist == "triangular":
            min_pct = params.get("min_pct", -20)
            mode_pct = params.get("mode_pct", 0)
            max_pct = params.get("max_pct", 20)
            return 1.0 + rng.triangular(min_pct, mode_pct, max_pct) / 100.0
        elif dist == "lognormal":
            mean_pct = params.get("mean_pct", 0)
            std_pct = params.get("std_pct", 10)
            return np.exp(
                rng.normal(np.log(1.0 + mean_pct / 100.0), std_pct / 100.0)
            )
        else:
            raise ValueError(f"Unknown distribution: {var.distribution}")

    @staticmethod
    def _sample_value(rng: np.random.Generator, var: VariableDistribution) -> float:
        """Sample an absolute value using the declared existing distribution family."""
        params = var.params
        dist = var.distribution.lower()
        if dist == "normal":
            return float(rng.normal(params.get("mean", 0.0), params.get("std", 10.0)))
        if dist == "uniform":
            return float(rng.uniform(params.get("min", -20.0), params.get("max", 20.0)))
        if dist == "triangular":
            return float(
                rng.triangular(
                    params.get("min", -20.0),
                    params.get("mode", 0.0),
                    params.get("max", 20.0),
                )
            )
        if dist == "lognormal":
            return float(rng.lognormal(params.get("mean", 0.0), params.get("std", 1.0)))
        raise ValueError(f"Unknown distribution: {var.distribution}")

    @classmethod
    def _sample(cls, rng: np.random.Generator, var: VariableDistribution) -> float:
        """Sample one declared value and reject, rather than clip, domain violations."""
        value = cls._sample_multiplier(rng, var) if var.sampling_mode == "multiplier" else cls._sample_value(rng, var)
        if not math.isfinite(value):
            raise ValueError("sample is not finite")
        if var.lower_bound is not None and value < var.lower_bound:
            raise ValueError("sample is below the declared domain")
        if var.upper_bound is not None and value > var.upper_bound:
            raise ValueError("sample is above the declared domain")
        return value

    def _run_simulations(
        self,
        df: pd.DataFrame,
        variables: List[VariableDistribution],
        n_simulations: int,
        target_metrics: List[str],
        calculator: MetricsCalculator,
        *,
        seed: Optional[int] = None,
    ) -> Dict[str, np.ndarray]:
        """Run reproducible simulations; invalid samples remain explicit as ``nan``."""
        rng = np.random.default_rng(seed)
        results = {metric: np.full(n_simulations, np.nan, dtype=float) for metric in target_metrics}

        for i in range(n_simulations):
            try:
                df_sim = df.copy()
                for var in variables:
                    sampled = self._sample(rng, var)
                    if var.sampling_mode == "multiplier":
                        df_sim[var.column] = df_sim[var.column] * sampled
                    else:
                        df_sim[var.column] = sampled

                values = {metric: calculator.get_base_value(df_sim, metric) for metric in target_metrics}
                if any(not math.isfinite(value) for value in values.values()):
                    continue
                for metric, value in values.items():
                    results[metric][i] = value
            except (ArithmeticError, TypeError, ValueError):
                # Samples outside the domain, invalid formula results and
                # transform failures are counted by the caller from NaNs.
                continue

        return results

    async def _execute(self, **kwargs) -> ToolResult:
        """Execute Monte Carlo simulation."""
        try:
            input_data = MonteCarloInput(**kwargs)
        except Exception as e:
            return ToolResult(success=False, result={}, error=f"Invalid input: {e}")

        # Validate n_simulations
        if input_data.n_simulations > MAX_SIMULATIONS:
            return ToolResult(
                success=False, result={},
                error=f"n_simulations ({input_data.n_simulations}) exceeds maximum ({MAX_SIMULATIONS})",
            )
        if input_data.n_simulations < MIN_SIMULATIONS:
            return ToolResult(
                success=False, result={},
                error=f"n_simulations ({input_data.n_simulations}) below minimum ({MIN_SIMULATIONS})",
            )

        try:
            df = self._get_dataframe(input_data.df_name)
        except ValueError as e:
            return ToolResult(success=False, result={}, error=str(e))

        # Setup calculator
        calculator = MetricsCalculator()
        for dm in input_data.derived_metrics:
            calculator.register_metric(dm.name, dm.formula, dm.description or "")

        # Validate target metrics
        for metric in input_data.target_metrics:
            try:
                calculator.get_base_value(df, metric)
            except Exception as e:
                return ToolResult(
                    success=False, result={},
                    error=f"Cannot calculate metric '{metric}': {e}",
                )

        # Validate variables
        for var in input_data.variables:
            if var.column is None or var.column not in df.columns:
                return ToolResult(
                    success=False, result={},
                    error=f"Variable column '{var.column}' not found in dataset",
                )

        seed = input_data.seed if input_data.seed is not None else secrets.randbits(63)

        # Run simulations
        try:
            sim_results = self._run_simulations(
                df,
                input_data.variables,
                input_data.n_simulations,
                input_data.target_metrics,
                calculator,
                seed=seed,
            )
        except Exception as e:
            return ToolResult(
                success=False, result={},
                error=f"Simulation error: {e}",
            )

        # Calculate percentiles
        jointly_valid = np.ones(input_data.n_simulations, dtype=bool)
        for values in sim_results.values():
            jointly_valid &= np.isfinite(values)
        valid_count = int(jointly_valid.sum())
        invalid_count = input_data.n_simulations - valid_count
        if valid_count == 0:
            return ToolResult(
                success=False,
                result={},
                error="Simulation error: no valid samples were produced",
                metadata={"seed": seed, "valid_samples": 0, "invalid_samples": invalid_count},
            )

        percentile_data = {}
        for metric, values in sim_results.items():
            valid_values = values[jointly_valid]
            pcts = np.percentile(valid_values, [l * 100 for l in input_data.confidence_levels])
            percentile_data[metric] = {
                f"P{int(cl * 100)}": pct
                for cl, pct in zip(input_data.confidence_levels, pcts)
            }
            percentile_data[metric]["mean"] = float(np.mean(valid_values))
            percentile_data[metric]["std"] = float(np.std(valid_values))

        violation_probabilities = {
            metric: float(np.count_nonzero(sim_results[metric][jointly_valid] > limit) / valid_count)
            for metric, limit in input_data.constraint_limits.items()
            if metric in sim_results
        }

        # Format output
        var_desc = ", ".join(
            f"{v.column} ({v.distribution})" for v in input_data.variables
        )
        lines = [
            f"Monte Carlo Simulation ({input_data.n_simulations:,} runs):",
            f"Variables: {var_desc}",
            "",
        ]

        # Percentile table
        pct_labels = [f"P{int(cl * 100)}" for cl in input_data.confidence_levels]
        header = "| Metric | " + " | ".join(pct_labels) + " |"
        sep = "|--------|" + "|".join(["--------"] * len(pct_labels)) + "|"
        lines.append(header)
        lines.append(sep)

        for metric, pdata in percentile_data.items():
            vals = [f"${pdata[lbl]:,.0f}" for lbl in pct_labels]
            lines.append(f"| {metric} | " + " | ".join(vals) + " |")

        lines.append("")
        for metric, pdata in percentile_data.items():
            lines.append(
                f"{metric}: mean=${pdata['mean']:,.0f}, std=${pdata['std']:,.0f}"
            )

        return ToolResult(
            success=True,
            result="\n".join(lines),
            metadata={
                "percentiles": percentile_data,
                "n_simulations": input_data.n_simulations,
                "valid_samples": valid_count,
                "invalid_samples": invalid_count,
                "invalid_fraction": invalid_count / input_data.n_simulations,
                "constraint_violation_probability": violation_probabilities,
                "seed": seed,
                "environment_versions": {"numpy": np.__version__, "pandas": pd.__version__},
            },
        )
