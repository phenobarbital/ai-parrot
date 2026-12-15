"""Linear, polynomial and log regression with explicit prediction inputs."""

from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from scipy import stats as scipy_stats

from .abstract import ToolResult
from ._analysis_data import AnalysisDataTool


class RegressionInput(BaseModel):
    """Input schema for RegressionAnalysisTool."""

    df_name: str = Field(description="Name or alias of the dataset")
    target: str = Field(description="Dependent numeric variable (Y) to predict")
    predictors: list[str] = Field(
        min_length=1,
        description="Predictors, including relevant confounders such as store size and prior-period sales",
    )
    model_type: Literal["linear", "polynomial", "log"] = Field(
        default="linear", description="Linear, degree-2 numeric terms, or log of positive numeric predictors"
    )
    categorical_predictors: list[str] = Field(
        default_factory=list,
        description="Additional columns to treat as categorical (e.g. numeric codes); text/categories are automatic",
    )
    predict_at: dict[str, float | str | bool] | None = Field(
        default=None, description="Prediction values for EVERY predictor; use original categorical labels"
    )
    include_diagnostics: bool = Field(default=True, description="Include coefficient tests and confidence intervals")


class RegressionAnalysisTool(AnalysisDataTool):
    """Fit observational associations, with explicit controls and categorical reference levels."""

    args_schema: type[BaseModel] = RegressionInput

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            name="regression_analysis",
            description=(
                "Fit linear, polynomial, or log regression with numeric and categorical predictors. "
                "Include relevant confounders (store size, prior-period sales); coefficients are associations, "
                "not causal effects. Predictions require all predictors. Returns coefficient confidence "
                "intervals and prediction intervals."
            ),
            **kwargs,
        )

    @staticmethod
    def _design(
        frame: pd.DataFrame, args: RegressionInput
    ) -> tuple[np.ndarray, list[str], np.ndarray | None, dict[str, Any]]:
        """Build training and prediction features together, preserving their exact ordering."""
        prediction = args.predict_at
        if prediction is not None:
            missing = set(args.predictors) - prediction.keys()
            extra = prediction.keys() - set(args.predictors)
            if missing or extra:
                raise ValueError(
                    f"predict_at must contain every predictor exactly; missing={sorted(missing)}, "
                    f"unknown={sorted(extra)}"
                )
        if set(args.categorical_predictors) - set(args.predictors):
            raise ValueError("categorical_predictors must be a subset of predictors")

        parts, names, new_values = [], [], []
        numeric_parts, numeric_names, numeric_values = [], [], []
        encoding: dict[str, Any] = {}
        for name in args.predictors:
            column = frame[name]
            categorical = (
                name in args.categorical_predictors
                or isinstance(column.dtype, pd.CategoricalDtype)
                or pd.api.types.is_bool_dtype(column.dtype)
                or not pd.api.types.is_numeric_dtype(column.dtype)
            )
            if categorical:
                levels = column.unique().tolist()
                if len(levels) < 2:
                    raise ValueError(f"Categorical predictor '{name}' needs at least two observed levels")
                if prediction is not None and prediction[name] not in levels:
                    raise ValueError(f"Unknown category for '{name}': {prediction[name]!r}; expected {levels}")
                encoding[name] = {"reference": levels[0], "levels": levels}
                for level in levels[1:]:
                    parts.append((column == level).to_numpy(dtype=float))
                    names.append(f"{name}[{level}]")
                    if prediction is not None:
                        new_values.append(float(prediction[name] == level))
            else:
                values = column.to_numpy(dtype=float)
                new_value = float(prediction[name]) if prediction is not None else None
                if not np.isfinite(values).all() or (new_value is not None and not np.isfinite(new_value)):
                    raise ValueError(f"Predictor '{name}' must contain finite values")
                if args.model_type == "log":
                    if (values <= 0).any() or (new_value is not None and new_value <= 0):
                        raise ValueError(f"Log predictor '{name}' must be strictly positive")
                    values = np.log(values)
                    new_value = np.log(new_value) if new_value is not None else None
                feature_name = f"log({name})" if args.model_type == "log" else name
                parts.append(values)
                names.append(feature_name)
                numeric_parts.append(values)
                numeric_names.append(name)
                if prediction is not None:
                    new_values.append(new_value)
                    numeric_values.append(new_value)
        if args.model_type == "polynomial":
            parts.extend(values**2 for values in numeric_parts)
            names.extend(f"{name}^2" for name in numeric_names)
            new_values.extend(value**2 for value in numeric_values)
        if len({"intercept", *names}) != len(names) + 1:
            raise ValueError("Predictor feature names collide; rename the conflicting columns or categories")
        design = np.column_stack(parts)
        new = np.array(new_values, dtype=float) if prediction is not None else None
        if not np.isfinite(design).all() or (new is not None and not np.isfinite(new).all()):
            raise ValueError("Transformed predictors must contain finite values")
        return design, names, new, encoding

    def _fit_linear(self, X: np.ndarray, y: np.ndarray, predictor_names: list[str]) -> dict[str, Any]:
        """Fit full-rank OLS with positive residual degrees of freedom."""
        n = len(y)
        design = np.column_stack([np.ones(n), X])
        k = design.shape[1]
        if n <= k:
            raise ValueError(f"Need more observations ({n}) than fitted coefficients ({k}) for inference")
        coeffs, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
        if rank < k:
            raise ValueError("Predictors are collinear or constant; remove redundant predictors")
        resid = y - design @ coeffs
        ss_res = float(resid @ resid)
        centered = y - y.mean()
        ss_tot = float(centered @ centered)
        if ss_tot == 0:
            raise ValueError("Target must vary to estimate a meaningful regression")
        r_squared = 1 - ss_res / ss_tot
        mse = ss_res / (n - k)
        inverse = np.linalg.pinv(design)
        covariance = inverse @ inverse.T
        se = np.sqrt(np.maximum(mse * covariance.diagonal(), 0))
        t_stats = np.divide(coeffs, se, out=np.full(k, np.inf), where=se > 0)
        t_stats[(se == 0) & (coeffs == 0)] = 0
        p_values = 2 * scipy_stats.t.sf(np.abs(t_stats), df=n - k)
        margin = scipy_stats.t.ppf(0.975, df=n - k) * se
        return {
            "coefficients": coeffs,
            "names": ["intercept", *predictor_names],
            "std_errors": se,
            "t_statistics": t_stats,
            "p_values": p_values,
            "confidence_intervals": np.column_stack([coeffs - margin, coeffs + margin]),
            "r_squared": r_squared,
            "adj_r_squared": 1 - (1 - r_squared) * (n - 1) / (n - k),
            "residuals": resid,
            "mse": mse,
            "X_design": design,
            "covariance": covariance,
            "n": n,
            "k": k,
        }

    def _predict_with_ci(
        self, X_new: np.ndarray, fit_result: dict[str, Any], alpha: float = 0.05
    ) -> tuple[float, float, float]:
        """Return a prediction and its interval for a new individual observation."""
        design = np.concatenate([[1], X_new])
        value = design @ fit_result["coefficients"]
        variance = fit_result["mse"] * (1 + design @ fit_result["covariance"] @ design)
        critical = scipy_stats.t.ppf(1 - alpha / 2, df=fit_result["n"] - fit_result["k"])
        margin = critical * np.sqrt(max(variance, 0))
        return float(value), float(value - margin), float(value + margin)

    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Validate data, fit the requested model and report its limitations."""
        try:
            args = RegressionInput(**kwargs)
            frame = self._get_dataframe(args.df_name)
            if not frame.columns.is_unique:
                raise ValueError("Dataset column names must be unique")
            if len(set(args.predictors)) != len(args.predictors) or args.target in args.predictors:
                raise ValueError("Predictors must be unique and must not include the target")
            columns = [args.target, *args.predictors]
            missing = [name for name in columns if name not in frame.columns]
            if missing:
                raise ValueError(f"Columns not found: {missing}")
            clean = frame[columns].dropna()
            if len(clean) < 3:
                raise ValueError("Not enough data points (need at least 3 complete rows)")
            y = clean[args.target].to_numpy(dtype=float)
            if not np.isfinite(y).all():
                raise ValueError("Target must contain finite numeric values")
            X, names, new, encoding = self._design(clean, args)
            fit = self._fit_linear(X, y, names)
            return self._format_result(args, fit, new, encoding, len(frame) - len(clean))
        except (ValueError, TypeError, KeyError, OverflowError, np.linalg.LinAlgError) as exc:
            return ToolResult(success=False, status="error", result={}, error=str(exc))

    def _format_result(
        self,
        args: RegressionInput,
        fit: dict[str, Any],
        new: np.ndarray | None,
        encoding: dict[str, Any],
        dropped_rows: int,
    ) -> ToolResult:
        """Expose intervals and caveats in both text and structured metadata."""
        warnings = [
            "Observational regression estimates associations, not causal effects. Include relevant confounders "
            "such as store size and baseline (prior-period sales); omitted controls can bias coefficients.",
            "OLS intervals assume independent, homoscedastic errors; repeated stores or time periods may require "
            "a different error model.",
        ]
        if dropped_rows:
            warnings.append(f"Dropped {dropped_rows} rows with missing values.")
        lines = [f"{args.model_type.capitalize()} Regression: {args.target} ~ {' + '.join(args.predictors)}"]
        equation = [f"{fit['coefficients'][0]:,.2f}"]
        equation.extend(
            f"{coef:+,.2f} * {name}" for name, coef in zip(fit["names"][1:], fit["coefficients"][1:], strict=True)
        )
        lines.extend(
            [
                f"Model: {args.target} = {' '.join(equation)}",
                f"R-squared: {fit['r_squared']:.4f}",
                f"Adjusted R-squared: {fit['adj_r_squared']:.4f}",
            ]
        )
        for name, spec in encoding.items():
            lines.append(f"Categorical reference for {name}: {spec['reference']!r}; levels: {spec['levels']}")
        intervals = {
            name: bounds.tolist() for name, bounds in zip(fit["names"], fit["confidence_intervals"], strict=True)
        }
        if args.include_diagnostics:
            lines.extend(
                [
                    "| Predictor | Coefficient | Std Error | p-value | 95% coefficient CI |",
                    "|-----------|-------------|-----------|---------|--------------------|",
                ]
            )
            for i, name in enumerate(fit["names"]):
                low, high = intervals[name]
                lines.append(
                    f"| {name} | {fit['coefficients'][i]:.4f} | {fit['std_errors'][i]:.4f} | "
                    f"{fit['p_values'][i]:.4g} | [{low:.4f}, {high:.4f}] |"
                )
        metadata = {
            "r_squared": fit["r_squared"],
            "adj_r_squared": fit["adj_r_squared"],
            "coefficients": dict(zip(fit["names"], fit["coefficients"].tolist(), strict=True)),
            "coefficient_confidence_intervals": intervals,
            "categorical_encoding": encoding,
            "n_observations": fit["n"],
            "dropped_rows": dropped_rows,
            "warnings": warnings,
        }
        if new is not None:
            value, low, high = self._predict_with_ci(new, fit)
            lines.append(
                f"Prediction at {args.predict_at}: {value:,.2f} "
                f"(95% prediction interval: [{low:,.2f}, {high:,.2f}])"
            )
            metadata["prediction"] = {"value": value, "prediction_interval": [low, high], "level": 0.95}
        lines.extend(f"Warning: {warning}" for warning in warnings)
        return ToolResult(success=True, result="\n".join(lines), metadata=metadata)
