"""
Correlation Analysis Tool - Analyze correlations between a key column and other columns.

FEAT-423: matplotlib/seaborn replaced with altair. Heatmap and bar chart
outputs are Vega-Lite JSON specs the frontend renders natively, instead of
base64-encoded PNG images.
"""

import asyncio
from typing import Any, ClassVar, Dict, Optional, List
from enum import Enum
from pathlib import Path
from datetime import datetime
import json
import altair as alt
import pandas as pd
import numpy as np
from pydantic import BaseModel, Field
from ._analysis_data import AnalysisDataTool


class CorrelationMethod(str, Enum):
    """Available correlation methods."""

    PEARSON = "pearson"
    SPEARMAN = "spearman"
    KENDALL = "kendall"


class OutputFormat(str, Enum):
    """Available output formats."""

    JSON = "json"
    DATAFRAME = "dataframe"
    HEATMAP = "heatmap"
    ALL = "all"


class CorrelationAnalysisArgs(BaseModel):
    """Arguments schema for Correlation Analysis."""

    dataframe: Any = Field(
        description="Name or alias (df1, df2, ...) of a loaded dataset; Python callers may also pass a DataFrame",
        json_schema_extra={"type": "string"},
    )
    key_column: str = Field(description="Column name to use as the key for correlation comparison")
    comparison_columns: Optional[List[str]] = Field(
        default=None,
        description="List of column names to compare with key column. If None, uses all numeric columns except key column",
    )
    correlation_method: CorrelationMethod = Field(
        default=CorrelationMethod.PEARSON, description="Correlation method to use: pearson, spearman, or kendall"
    )
    output_format: OutputFormat = Field(
        default=OutputFormat.ALL, description="Output format: json, dataframe, heatmap, or all"
    )
    min_correlation_threshold: float = Field(
        default=0.0, ge=0.0, le=1.0, description="Minimum absolute correlation value to include in results"
    )
    sort_by_correlation: bool = Field(
        default=True, description="Sort results by absolute correlation value (descending)"
    )
    exclude_self_correlation: bool = Field(
        default=True, description="Exclude the key column from correlation with itself"
    )
    filename: Optional[str] = Field(
        default=None, description="Optional filename to save the heatmap Vega-Lite spec as JSON (without extension)"
    )
    heatmap_style: str = Field(
        default="coolwarm",
        description="Vega-Lite color scheme for the heatmap: coolwarm (mapped "
        "to 'redblue'), viridis, plasma, turbo, etc. — see "
        "https://vega.github.io/vega/docs/schemes/",
    )
    figure_size: tuple = Field(default=(10, 8), description="Figure size for heatmap (width, height)")


class CorrelationAnalysisTool(AnalysisDataTool):
    """
    Analyze correlations between a key column and other columns in a named dataset or DataFrame.

    Returns pairwise sample counts and reasons for undefined coefficients. Names and aliases
    resolve against the current request's catalog.

    This tool helps identify relationships between a target variable and potential
    predictor variables, useful for business analytics, feature selection, and
    exploratory data analysis.
    """

    name: str = "correlation_analysis"
    description: str = "Analyze correlations between a key column and other columns in a DataFrame"
    args_schema = CorrelationAnalysisArgs
    return_direct: bool = False

    # matplotlib/seaborn colormap names -> closest Vega-Lite scheme
    # (FEAT-423). Names not in this map (viridis, plasma, turbo, ...) are
    # already valid Vega-Lite scheme names and pass through unchanged.
    _CMAP_TO_VEGA_SCHEME: ClassVar[Dict[str, str]] = {
        "coolwarm": "redblue",
        "RdYlBu_r": "redyellowblue",
        "RdYlGn": "redyellowgreen",
        "bwr": "blueorange",
    }

    def _default_output_dir(self) -> Optional[Path]:
        """Default output directory for correlation analysis results."""
        return self.static_dir / "correlation_analysis" if self.static_dir else None

    def _calculate_correlations(
        self,
        df: pd.DataFrame,
        key_column: str,
        comparison_columns: List[str],
        method: str,
    ) -> tuple[pd.Series, Dict[str, int], Dict[str, str]]:
        """Calculate coefficients using pairwise complete observations, preserving undefined results.

        Counts are the rows where both values are non-null. Non-finite numeric values invalidate
        a coefficient instead of silently changing its sample. Reasons remain separate from values.
        """
        correlations: Dict[str, Optional[float]] = {}
        pairwise_n: Dict[str, int] = {}
        reasons: Dict[str, str] = {}
        key_data = df[key_column]
        for column in comparison_columns:
            other = df[column]
            mask = key_data.notna() & other.notna()
            left, right = key_data[mask], other[mask]
            pairwise_n[column] = int(mask.sum())
            correlations[column] = None
            try:
                if pairwise_n[column] < 2:
                    reasons[column] = "insufficient_pairs"
                elif not pd.api.types.is_numeric_dtype(left) or not pd.api.types.is_numeric_dtype(right):
                    reasons[column] = "non_numeric_column"
                elif (
                    not np.isfinite(left.to_numpy(dtype=float)).all()
                    or not np.isfinite(right.to_numpy(dtype=float)).all()
                ):
                    reasons[column] = "non_finite_values"
                elif left.nunique() < 2 or right.nunique() < 2:
                    reasons[column] = "constant_column"
                else:
                    value = float(left.corr(right, method=method))
                    if np.isfinite(value):
                        correlations[column] = value
                    else:
                        reasons[column] = "undefined_coefficient"
            except Exception as exc:
                self.logger.warning("Correlation calculation failed for %s: %s", column, exc)
                reasons[column] = f"calculation_error: {exc}"
        return pd.Series(correlations, dtype=float), pairwise_n, reasons

    def _create_correlation_heatmap(
        self, correlations: pd.Series, key_column: str, style: str = "coolwarm", figure_size: tuple = (10, 8)
    ) -> Dict[str, Any]:
        """
        Create a correlation heatmap using altair (FEAT-423).

        Args:
            correlations: Series with correlation values
            key_column: Name of the key column
            style: Vega-Lite color scheme (matplotlib/seaborn cmap names are
                translated via ``_CMAP_TO_VEGA_SCHEME``)
            figure_size: Figure size tuple (used to scale chart dimensions)

        Returns:
            Vega-Lite JSON spec (dict) for the heatmap, or ``{}`` on error.
        """
        try:
            heatmap_df = pd.DataFrame(
                {
                    "key": key_column,
                    "variable": correlations.index,
                    "correlation": correlations.values,
                }
            )

            scheme = self._CMAP_TO_VEGA_SCHEME.get(style, style)
            chart = (
                alt.Chart(heatmap_df)
                .mark_rect()
                .encode(
                    x=alt.X("variable:N", title="Variables", sort=None),
                    y=alt.Y("key:N", title="Key Variable"),
                    color=alt.Color(
                        "correlation:Q",
                        scale=alt.Scale(scheme=scheme, domain=[-1, 1]),
                        legend=alt.Legend(title="Correlation Coefficient"),
                    ),
                    tooltip=["variable", alt.Tooltip("correlation:Q", format=".3f")],
                )
                .properties(
                    title=f"Correlation Analysis: {key_column} vs Other Variables",
                    width=min(60 * max(len(correlations), 1), int(figure_size[0] * 80)),
                    height=int(figure_size[1] * 15),
                )
            )

            return chart.to_dict()

        except Exception as e:
            self.logger.error(f"Error creating heatmap: {e}")
            return {}

    def _create_bar_chart(
        self, correlations: pd.Series, key_column: str, figure_size: tuple = (12, 6)
    ) -> Dict[str, Any]:
        """
        Create a bar chart of correlations using altair (FEAT-423).

        Args:
            correlations: Series with correlation values
            key_column: Name of the key column
            figure_size: Figure size tuple (used to scale chart dimensions)

        Returns:
            Vega-Lite JSON spec (dict) for the bar chart, or ``{}`` on error.
        """
        try:
            # Sort by absolute correlation value
            sorted_corr = correlations.reindex(correlations.abs().sort_values(ascending=True).index)

            bar_df = pd.DataFrame(
                {
                    "variable": sorted_corr.index,
                    "correlation": sorted_corr.values,
                }
            )

            chart = (
                alt.Chart(bar_df)
                .mark_bar()
                .encode(
                    y=alt.Y("variable:N", sort=None, title=None),
                    x=alt.X("correlation:Q", title="Correlation Coefficient"),
                    color=alt.condition(
                        alt.datum.correlation < 0,
                        alt.value("#E74C3C"),
                        alt.value("#4A90D9"),
                    ),
                    tooltip=["variable", alt.Tooltip("correlation:Q", format=".3f")],
                )
                .properties(
                    title=f"Correlation Analysis: {key_column} vs Other Variables",
                    width=int(figure_size[0] * 40),
                    height=max(200, 25 * len(sorted_corr)),
                )
            )

            return chart.to_dict()

        except Exception as e:
            self.logger.error(f"Error creating bar chart: {e}")
            return {}

    async def _execute(
        self,
        dataframe: str | pd.DataFrame,
        key_column: str,
        comparison_columns: Optional[List[str]] = None,
        correlation_method: CorrelationMethod = CorrelationMethod.PEARSON,
        output_format: OutputFormat = OutputFormat.ALL,
        min_correlation_threshold: float = 0.0,
        sort_by_correlation: bool = True,
        exclude_self_correlation: bool = True,
        filename: Optional[str] = None,
        heatmap_style: str = "coolwarm",
        figure_size: tuple = (10, 8),
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """
        Execute correlation analysis.

        Returns:
            Dictionary containing correlation results in requested formats
        """

        # Names resolve lazily; direct DataFrames remain supported for Python callers.
        dataset_name = dataframe if isinstance(dataframe, str) else None
        if dataset_name is not None:
            dataframe = self._get_dataframe(dataset_name)
        if not isinstance(dataframe, pd.DataFrame):
            raise ValueError("Input must be a dataset name/alias or a pandas DataFrame")
        if not dataframe.columns.is_unique:
            raise ValueError("Dataset column names must be unique")
        correlation_method = CorrelationMethod(correlation_method)
        output_format = OutputFormat(output_format)

        if dataframe.empty:
            raise ValueError("DataFrame is empty")

        if key_column not in dataframe.columns:
            raise ValueError(f"Key column '{key_column}' not found in DataFrame")

        # Check if key column is numeric for pearson correlation
        if correlation_method == CorrelationMethod.PEARSON and not pd.api.types.is_numeric_dtype(dataframe[key_column]):
            raise ValueError(f"Key column '{key_column}' must be numeric for Pearson correlation")

        self.logger.info(f"Starting correlation analysis for key column: {key_column}")

        # Determine comparison columns
        if comparison_columns is None:
            # Use all numeric columns except the key column
            numeric_columns = dataframe.select_dtypes(include=[np.number]).columns.tolist()
            comparison_columns = [col for col in numeric_columns if col != key_column]
            self.logger.info(f"Using all numeric columns except key: {len(comparison_columns)} columns")
        else:
            # Validate provided columns
            missing_columns = [col for col in comparison_columns if col not in dataframe.columns]
            if missing_columns:
                raise ValueError(f"Columns not found in DataFrame: {missing_columns}")

        # Exclude self-correlation if requested
        if exclude_self_correlation and key_column in comparison_columns:
            comparison_columns = [col for col in comparison_columns if col != key_column]

        if not comparison_columns:
            raise ValueError("No valid comparison columns found")

        # Calculate all requested pairs; diagnostics also survive numeric threshold filtering.
        correlations, pairwise_n, reasons = self._calculate_correlations(
            dataframe, key_column, comparison_columns, correlation_method.value
        )
        if min_correlation_threshold > 0:
            correlations = correlations[correlations.isna() | (correlations.abs() >= min_correlation_threshold)]
        if sort_by_correlation:
            correlations = correlations.reindex(correlations.abs().sort_values(ascending=False).index)
        valid = correlations.dropna()
        positive, negative = valid[valid > 0], valid[valid < 0]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        records = [
            {
                "column": column,
                "correlation": float(value) if pd.notna(value) else None,
                "n": pairwise_n[column],
                "reason": reasons.get(column),
            }
            for column, value in correlations.items()
        ]
        result = {
            "dataset": dataset_name,
            "rows": len(dataframe),
            "pairwise_n": pairwise_n,
            "undefined_correlations": reasons,
            "key_column": key_column,
            "correlation_method": correlation_method.value,
            "comparison_columns_count": len(comparison_columns),
            "valid_correlations_count": len(valid),
            "timestamp": timestamp,
            "analysis_summary": {
                "highest_positive_correlation": {
                    "column": positive.idxmax() if len(positive) else None,
                    "value": float(positive.max()) if len(positive) else None,
                },
                "highest_negative_correlation": {
                    "column": negative.idxmin() if len(negative) else None,
                    "value": float(negative.min()) if len(negative) else None,
                },
                "mean_absolute_correlation": float(valid.abs().mean()) if len(valid) else None,
                "strong_correlations_count": int((valid.abs() >= 0.7).sum()),
            },
        }
        if output_format in [OutputFormat.JSON, OutputFormat.ALL]:
            result["json_output"] = {
                "correlations": {entry["column"]: entry["correlation"] for entry in records},
                "sorted_correlations": records,
            }
        if output_format in [OutputFormat.DATAFRAME, OutputFormat.ALL]:
            table_records = [
                {**entry, "abs_correlation": abs(entry["correlation"]) if entry["correlation"] is not None else None}
                for entry in records
            ]
            correlation_df = pd.DataFrame(
                table_records, columns=["column", "correlation", "abs_correlation", "n", "reason"]
            )
            result["dataframe_output"] = {
                "correlation_dataframe": table_records,
                "dataframe_shape": correlation_df.shape,
                "dataframe_html": correlation_df.to_html(classes="correlation-table", table_id="correlation-results"),
            }

        if output_format in [OutputFormat.HEATMAP, OutputFormat.ALL]:
            # Create heatmap
            heatmap_spec = (
                self._create_correlation_heatmap(valid, key_column, heatmap_style, figure_size) if len(valid) else {}
            )

            # Create bar chart
            bar_chart_spec = self._create_bar_chart(valid, key_column, figure_size) if len(valid) else {}

            result["heatmap_output"] = {
                # Vega-Lite JSON specs (FEAT-423) — the frontend renders
                # these natively; no base64 image bytes are produced.
                "heatmap_vegalite": heatmap_spec,
                "bar_chart_vegalite": bar_chart_spec,
                "heatmap_style": heatmap_style,
                "figure_size": figure_size,
            }

            # Save heatmap spec to file if filename provided
            if filename and heatmap_spec:
                try:
                    if not filename.endswith(".json"):
                        filename = f"{filename}_{timestamp}.json"

                    # Ensure output directory exists
                    if self.output_dir:
                        self.output_dir.mkdir(parents=True, exist_ok=True)
                        file_path = self.output_dir / filename
                    else:
                        file_path = Path(filename)

                    await asyncio.to_thread(file_path.write_text, json.dumps(heatmap_spec, indent=2), encoding="utf-8")

                    self.logger.info(f"Heatmap Vega-Lite spec saved to: {file_path}")

                    result["heatmap_output"].update(
                        {
                            "file_path": str(file_path),
                            "file_url": self.to_static_url(file_path),
                            "file_size": file_path.stat().st_size,
                        }
                    )

                except Exception as e:
                    self.logger.error(f"Failed to save heatmap: {e}")
                    result["heatmap_output"]["save_error"] = str(e)

        return result
