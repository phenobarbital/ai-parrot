"""
StatisticalTestsTool — t-test, ANOVA, chi-square, normality.

Validates whether differences between groups or scenarios are
statistically significant.
"""

from typing import Any, List, Literal, Optional, Type

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from scipy import stats as scipy_stats

from .abstract import ToolResult
from ._analysis_data import AnalysisDataTool


class StatisticalTestInput(BaseModel):
    """Input schema for StatisticalTestsTool."""

    df_name: str = Field(description="Name or alias of the dataset")
    test_type: str = Field(
        description=("Test type: 'ttest', 'anova', 'chi_square', " "'mann_whitney', 'kruskal_wallis', 'normality'")
    )
    target_column: str = Field(description="Column to test")
    group_column: Optional[str] = Field(
        default=None,
        description="Categorical column defining groups (required for ttest, anova, etc.)",
    )
    groups: Optional[List[str | float | bool]] = Field(
        default=None,
        description="Specific group values to compare (default: all groups)",
    )
    alpha: float = Field(default=0.05, gt=0, lt=1, description="Family-wise significance level")
    number_of_tests: int = Field(
        default=1,
        ge=1,
        strict=True,
        description="Total hypotheses in the analysis family (e.g. 18 questions), including other calls; "
        "Bonferroni correction is applied when greater than 1. Independent calls are not tracked.",
    )
    alternative: Literal["two-sided", "less", "greater"] = Field(
        default="two-sided",
        description="Alternative hypothesis: 'two-sided', 'less', 'greater'",
    )


TEST_DISPATCH = {
    "ttest": "_run_ttest",
    "anova": "_run_anova",
    "chi_square": "_run_chi_square",
    "mann_whitney": "_run_mann_whitney",
    "kruskal_wallis": "_run_kruskal_wallis",
    "normality": "_run_normality",
}


class StatisticalTestsTool(AnalysisDataTool):
    """Run statistical hypothesis tests on dataset groups.

    Supports t-test, ANOVA, chi-square, Mann-Whitney, Kruskal-Wallis,
    and normality tests. Returns test statistic, p-value, effect size,
    and plain-language interpretation.
    """

    args_schema: Type[BaseModel] = StatisticalTestInput

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            name="statistical_tests",
            description=(
                "Run statistical hypothesis tests (t-test, ANOVA, chi-square, "
                "normality) to validate whether differences between groups "
                "are statistically significant. Specify number_of_tests for multiple comparisons; "
                "two-sample tests require exactly two groups."
            ),
            **kwargs,
        )

    def _extract_groups(
        self, df: pd.DataFrame, input_data: StatisticalTestInput
    ) -> tuple[List[np.ndarray], List[str | float | bool]]:
        """Extract group data arrays from DataFrame."""
        if not input_data.group_column:
            raise ValueError("group_column is required for this test")
        if input_data.group_column not in df.columns:
            raise ValueError(f"Group column '{input_data.group_column}' not found")

        group_values = input_data.groups
        if group_values is None:
            group_values = df[input_data.group_column].dropna().unique().tolist()

        if len(set(group_values)) != len(group_values):
            raise ValueError("groups must contain distinct values")
        groups = []
        for gv in group_values:
            mask = df[input_data.group_column] == gv
            data = df.loc[mask, input_data.target_column].dropna().values.astype(float)
            if len(data) == 0:
                raise ValueError(f"Group {gv!r} has no non-null observations or does not exist")
            if not np.isfinite(data).all():
                raise ValueError(f"Group {gv!r} must contain finite numeric values")
            groups.append(data)

        return groups, group_values

    @staticmethod
    def _cohens_d(group1: np.ndarray, group2: np.ndarray) -> float:
        """Cohen's d for two independent groups."""
        n1, n2 = len(group1), len(group2)
        var1, var2 = group1.var(ddof=1), group2.var(ddof=1)
        pooled_std = np.sqrt(((n1 - 1) * var1 + (n2 - 1) * var2) / (n1 + n2 - 2))
        if pooled_std == 0:
            return 0.0
        return float((group1.mean() - group2.mean()) / pooled_std)

    @staticmethod
    def _eta_squared(f_stat: float, df_between: int, df_within: int) -> float:
        """Eta-squared for ANOVA."""
        return float((f_stat * df_between) / (f_stat * df_between + df_within))

    def _interpret_effect_size(self, d: float) -> str:
        """Interpret Cohen's d."""
        ad = abs(d)
        if ad < 0.2:
            return "negligible"
        elif ad < 0.5:
            return "small"
        elif ad < 0.8:
            return "medium"
        else:
            return "large"

    def _interpret_pvalue(self, p_value: float, alpha: float, test_name: str, metric: str, groups: List[str]) -> str:
        """Generate plain-language interpretation."""
        group_str = " and ".join(str(g) for g in groups[:4])
        if p_value < alpha:
            return (
                f"The difference in {metric} between {group_str} "
                f"is statistically significant (p={p_value:.4f} < {alpha})"
            )
        return (
            f"No statistically significant difference in {metric} " f"between {group_str} (p={p_value:.4f} >= {alpha})"
        )

    def _run_ttest(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
        """Run independent two-sample t-test."""
        groups, group_names = self._extract_groups(df, input_data)
        if len(groups) != 2 or any(len(group) < 2 for group in groups):
            raise ValueError(
                "t-test requires exactly 2 groups with at least 2 observations each; "
                "select groups explicitly or use ANOVA/Kruskal-Wallis"
            )
        g1, g2 = groups[0], groups[1]

        stat, p_value = scipy_stats.ttest_ind(g1, g2, alternative=input_data.alternative)
        raw_p_value = float(p_value)
        p_value = min(raw_p_value * input_data.number_of_tests, 1.0)
        d = self._cohens_d(g1, g2)
        effect_label = self._interpret_effect_size(d)
        interpretation = self._interpret_pvalue(
            p_value,
            input_data.alpha,
            "T-Test",
            input_data.target_column,
            group_names[:2],
        )

        lines = [
            f"T-Test: {input_data.target_column} by {input_data.group_column} "
            f"({group_names[0]} vs {group_names[1]})",
            f"  t-statistic: {stat:.4f}",
            f"  p-value: {p_value:.4f}",
            f"  Effect size (Cohen's d): {d:.2f} ({effect_label})",
            "",
            f"Interpretation: {interpretation}",
        ]
        return self._test_result(lines, stat, raw_p_value, input_data, group_names)

    def _run_anova(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
        """Run one-way ANOVA."""
        groups, group_names = self._extract_groups(df, input_data)
        if len(groups) < 2:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error="ANOVA requires at least 2 groups with data",
            )

        f_stat, p_value = scipy_stats.f_oneway(*groups)
        raw_p_value = float(p_value)
        p_value = min(raw_p_value * input_data.number_of_tests, 1.0)
        df_between = len(groups) - 1
        df_within = sum(len(g) for g in groups) - len(groups)
        eta_sq = self._eta_squared(f_stat, df_between, df_within)
        interpretation = self._interpret_pvalue(
            p_value,
            input_data.alpha,
            "ANOVA",
            input_data.target_column,
            group_names,
        )

        lines = [
            f"One-Way ANOVA: {input_data.target_column} by {input_data.group_column}",
            f"  F-statistic: {f_stat:.4f}",
            f"  p-value: {p_value:.4f}",
            f"  Effect size (eta-squared): {eta_sq:.4f}",
            f"  Groups: {', '.join(str(g) for g in group_names)}",
            "",
            f"Interpretation: {interpretation}",
        ]
        return self._test_result(lines, f_stat, raw_p_value, input_data, group_names)

    def _run_chi_square(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
        """Run chi-squared test of independence."""
        if not input_data.group_column:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error="group_column is required for chi-square test",
            )

        if input_data.groups is not None:
            available = df[input_data.group_column].dropna().unique().tolist()
            if len(set(input_data.groups)) != len(input_data.groups) or any(
                group not in available for group in input_data.groups
            ):
                raise ValueError("groups must contain distinct observed values")
            df = df[df[input_data.group_column].isin(input_data.groups)]
        contingency = pd.crosstab(df[input_data.target_column], df[input_data.group_column])
        if min(contingency.shape) < 2:
            raise ValueError("Chi-square requires at least two observed levels in each column")
        chi2, raw_p_value, dof, expected = scipy_stats.chi2_contingency(contingency)
        minimum = float(expected.min())
        below_five = int((expected < 5).sum())
        valid = below_five == 0
        p_value = min(float(raw_p_value) * input_data.number_of_tests, 1.0)
        lines = [
            f"Chi-Square Test: {input_data.target_column} vs {input_data.group_column}",
            f"  Chi-square statistic: {chi2:.4f}",
            f"  Degrees of freedom: {dof}",
            f"  Minimum expected frequency: {minimum:.4f}; cells below 5: {below_five}/{expected.size}",
        ]
        warnings = []
        if not valid:
            warning = (
                "Chi-square approximation is unreliable: expected frequencies below 5. "
                "No significance conclusion is reported. Use an exact test (Fisher for 2x2), "
                "a permutation test, or collect more observations."
            )
            warnings.append(warning)
        else:
            decision = "Significant association" if p_value < input_data.alpha else "No significant association"
            lines.append(
                f"Interpretation: {decision} between {input_data.target_column} "
                f"and {input_data.group_column} (decision p={p_value:.4g})"
            )
        result = self._test_result(
            lines, chi2, raw_p_value, input_data, contingency.columns.tolist(), inference_valid=valid, warnings=warnings
        )
        result.metadata.update(
            expected_frequencies=expected.tolist(),
            minimum_expected_frequency=minimum,
            cells_below_five=below_five,
            degrees_of_freedom=int(dof),
            contingency=contingency.to_numpy().tolist(),
            target_levels=contingency.index.tolist(),
        )
        return result

    def _run_mann_whitney(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
        """Run Mann-Whitney U test (non-parametric two-sample)."""
        groups, group_names = self._extract_groups(df, input_data)
        if len(groups) != 2:
            raise ValueError(
                "Mann-Whitney requires exactly 2 groups with data; " "select groups explicitly or use Kruskal-Wallis"
            )
        g1, g2 = groups[0], groups[1]
        stat, p_value = scipy_stats.mannwhitneyu(g1, g2, alternative=input_data.alternative)
        raw_p_value = float(p_value)
        p_value = min(raw_p_value * input_data.number_of_tests, 1.0)
        interpretation = self._interpret_pvalue(
            p_value,
            input_data.alpha,
            "Mann-Whitney",
            input_data.target_column,
            group_names[:2],
        )

        lines = [
            f"Mann-Whitney U Test: {input_data.target_column} by {input_data.group_column}",
            f"  U-statistic: {stat:.4f}",
            f"  p-value: {p_value:.4f}",
            "",
            f"Interpretation: {interpretation}",
        ]
        return self._test_result(lines, stat, raw_p_value, input_data, group_names)

    def _run_kruskal_wallis(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
        """Run Kruskal-Wallis test (non-parametric ANOVA)."""
        groups, group_names = self._extract_groups(df, input_data)
        if len(groups) < 2:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error="Kruskal-Wallis requires at least 2 groups with data",
            )
        stat, p_value = scipy_stats.kruskal(*groups)
        raw_p_value = float(p_value)
        p_value = min(raw_p_value * input_data.number_of_tests, 1.0)
        interpretation = self._interpret_pvalue(
            p_value,
            input_data.alpha,
            "Kruskal-Wallis",
            input_data.target_column,
            group_names,
        )

        lines = [
            f"Kruskal-Wallis Test: {input_data.target_column} by {input_data.group_column}",
            f"  H-statistic: {stat:.4f}",
            f"  p-value: {p_value:.4f}",
            "",
            f"Interpretation: {interpretation}",
        ]
        return self._test_result(lines, stat, raw_p_value, input_data, group_names)

    def _run_normality(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
        """Run Shapiro-Wilk normality test."""
        if input_data.target_column not in df.columns:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error=f"Column '{input_data.target_column}' not found",
            )
        data = df[input_data.target_column].dropna().values.astype(float)
        if len(data) < 3:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error="At least 3 observations needed for normality test",
            )
        if not np.isfinite(data).all() or np.ptp(data) == 0:
            raise ValueError("Normality requires finite, nonconstant data")
        # Shapiro-Wilk has a sample size limit of 5000
        if len(data) > 5000:
            data = data[:5000]

        stat, p_value = scipy_stats.shapiro(data)

        raw_p_value = float(p_value)
        p_value = min(raw_p_value * input_data.number_of_tests, 1.0)
        lines = [
            f"Shapiro-Wilk Normality Test: {input_data.target_column}",
            f"  W-statistic: {stat:.4f}",
            f"  p-value: {p_value:.4f}",
            "",
        ]
        if p_value < input_data.alpha:
            lines.append(
                f"Interpretation: The distribution of {input_data.target_column} "
                f"is significantly non-normal (p={p_value:.4f} < {input_data.alpha})"
            )
        else:
            lines.append(
                f"Interpretation: Cannot reject normality for "
                f"{input_data.target_column} (p={p_value:.4f} >= {input_data.alpha})"
            )
        return self._test_result(lines, stat, raw_p_value, input_data, [])

    def _test_result(
        self,
        lines: list[str],
        statistic: float,
        p_value: float,
        args: StatisticalTestInput,
        groups: list[Any],
        *,
        inference_valid: bool = True,
        warnings: list[str] | None = None,
    ) -> ToolResult:
        """Apply family-size correction and make the scope of inference explicit."""
        if not np.isfinite(statistic) or not np.isfinite(p_value):
            raise ValueError("Test is undefined for these data (non-finite statistic or p-value)")
        adjusted = min(float(p_value) * args.number_of_tests, 1.0)
        warnings = list(warnings or [])
        if args.number_of_tests == 1:
            warnings.append(
                "Single-test inference; no multiple-comparison correction. "
                "For a family of questions set number_of_tests to the total, including other calls."
            )
        lines.extend(
            [
                f"Raw p-value: {p_value:.6g}",
                f"Decision p-value: {adjusted:.6g} "
                f"({'Bonferroni' if args.number_of_tests > 1 else 'uncorrected'}; "
                f"number_of_tests={args.number_of_tests}; alpha={args.alpha})",
            ]
        )
        lines.extend(f"Warning: {warning}" for warning in warnings)
        return ToolResult(
            success=True,
            result="\n".join(lines),
            metadata={
                "test_type": args.test_type,
                "statistic": float(statistic),
                "p_value": float(p_value),
                "adjusted_p_value": adjusted,
                "number_of_tests": args.number_of_tests,
                "correction": "bonferroni" if args.number_of_tests > 1 else "none",
                "alpha": args.alpha,
                "significant": bool(adjusted < args.alpha) if inference_valid else None,
                "inference_valid": inference_valid,
                "groups": groups,
                "warnings": warnings,
            },
        )

    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Execute the selected statistical test."""
        try:
            input_data = StatisticalTestInput(**kwargs)
        except Exception as e:
            return ToolResult(success=False, status="error", result={}, error=f"Invalid input: {e}")

        try:
            df = self._get_dataframe(input_data.df_name)
        except ValueError as e:
            return ToolResult(success=False, status="error", result={}, error=str(e))

        method_name = TEST_DISPATCH.get(input_data.test_type)
        if not method_name:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error=f"Unknown test type: '{input_data.test_type}'. " f"Available: {list(TEST_DISPATCH.keys())}",
            )

        try:
            if not df.columns.is_unique:
                raise ValueError("Dataset column names must be unique")
            required = [input_data.target_column]
            if input_data.group_column is not None:
                required.append(input_data.group_column)
            for column in required:
                if column not in df.columns:
                    raise ValueError(f"Column '{column}' not found")
            method = getattr(self, method_name)
            return method(df, input_data)
        except Exception as e:
            return ToolResult(
                success=False,
                status="error",
                result={},
                error=f"Error running {input_data.test_type}: {e}",
            )
