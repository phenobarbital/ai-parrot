"""Monthly civil-calendar projection for declared recurring, one-time and stock values."""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

import pandas as pd

from parrot_tools.whatif_models import MetricDefinition, TemporalConfig


# shortcut: monthly civil periods with actual days only; expand when an approved
# weekly or labor-calendar contract supplies independently verified conventions.


def _entity_tuple(row: pd.Series, entity_key: list[str]) -> tuple[Any, ...]:
    """Return the immutable entity key represented by one dataframe row."""
    return tuple(row[column] for column in entity_key)


def _parse_dates(frame: pd.DataFrame, column: str, label: str) -> pd.Series:
    """Parse one civil-date column and reject invalid non-null values."""
    parsed = pd.to_datetime(frame[column], errors="coerce")
    invalid = frame[column].notna() & parsed.isna()
    if invalid.any():
        raise ValueError(f"INVALID_DOMAIN: {label} column '{column}' contains invalid dates")
    if getattr(parsed.dt, "tz", None) is not None:
        raise ValueError(f"INVALID_DOMAIN: {label} column '{column}' must use timezone-free civil dates")
    return parsed.dt.normalize()


def _prepare_frame(frame: pd.DataFrame, config: TemporalConfig, label: str) -> dict[tuple[Any, ...], pd.Series]:
    """Validate and index one side of a projection without mutating it."""
    if frame.columns.duplicated().any():
        raise ValueError(f"DUPLICATE_COLUMN: {label} dataframe contains duplicate column names")

    required = set(config.entity_key) | set(config.column_kinds)
    if config.effective_from is not None:
        required.add(config.effective_from)
    if config.effective_to is not None:
        required.add(config.effective_to)
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"UNKNOWN_COLUMN: {label} dataframe is missing temporal columns {missing}")
    if frame[list(config.entity_key)].isna().any().any():
        raise ValueError(f"DUPLICATE_KEY: {label} dataframe contains null entity keys")
    if frame.duplicated(subset=config.entity_key).any():
        raise ValueError(f"DUPLICATE_KEY: {label} dataframe contains duplicate entity keys")

    prepared = frame.copy()
    if config.effective_from is not None:
        prepared["__whatif_effective_from"] = _parse_dates(prepared, config.effective_from, label)
    else:
        prepared["__whatif_effective_from"] = pd.NaT
    if config.effective_to is not None:
        prepared["__whatif_effective_to"] = _parse_dates(prepared, config.effective_to, label)
    else:
        prepared["__whatif_effective_to"] = pd.NaT

    for column in config.column_kinds:
        numeric = pd.to_numeric(prepared[column], errors="coerce")
        if numeric.isna().any() or not numeric.map(lambda value: math.isfinite(float(value))).all():
            raise ValueError(f"INVALID_DOMAIN: {label} temporal column '{column}' must contain finite numbers")
        prepared[column] = numeric.astype(float)

    return {_entity_tuple(row, config.entity_key): row for _, row in prepared.iterrows()}


def _active_bounds(row: pd.Series | None, config: TemporalConfig) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Resolve one row's explicit half-open active interval."""
    horizon_end = pd.Timestamp(config.end)
    if row is None:
        return horizon_end, horizon_end

    effective_from = row["__whatif_effective_from"]
    effective_to = row["__whatif_effective_to"]
    if pd.isna(effective_from):
        if not config.assume_active_for_horizon:
            raise ValueError("INVALID_DOMAIN: effective_from is required unless assume_active_for_horizon is true")
        effective_from = pd.Timestamp("1678-01-01")
    if pd.isna(effective_to):
        effective_to = pd.Timestamp("2261-12-31")
    if effective_from >= effective_to:
        raise ValueError("INVALID_DOMAIN: every entity interval must satisfy effective_from < effective_to")
    return pd.Timestamp(effective_from), pd.Timestamp(effective_to)


def _period_value(
    row: pd.Series | None,
    column: str,
    kind: str,
    period_start: pd.Timestamp,
    period_end: pd.Timestamp,
    config: TemporalConfig,
) -> float:
    """Project one declared value into one monthly civil period."""
    if row is None:
        return 0.0
    active_from, active_to = _active_bounds(row, config)
    value = float(row[column])
    if kind == "recurring":
        overlap_start = max(active_from, period_start)
        overlap_end = min(active_to, period_end)
        active_days = max((overlap_end - overlap_start).days, 0)
        return value * active_days / (period_end - period_start).days
    if kind == "one_time":
        if config.effective_from is None or pd.isna(row["__whatif_effective_from"]):
            if value != 0:
                raise ValueError("INVALID_DOMAIN: one_time values require an explicit effective_from date")
            return 0.0
        effect_date = pd.Timestamp(row["__whatif_effective_from"])
        return value if period_start <= effect_date < period_end else 0.0
    if kind == "stock":
        closing_day = period_end - pd.Timedelta(days=1)
        return value if active_from <= closing_day < active_to else 0.0
    raise ValueError(f"INVALID_DOMAIN: unknown temporal column kind '{kind}'")


def _ratio_value(row: Mapping[str, Any], definition: MetricDefinition, suffix: str) -> float | None:
    """Recalculate a declared ratio from its projected components."""
    numerator = row[f"{definition.numerator}_{suffix}"]
    denominator = row[f"{definition.denominator}_{suffix}"]
    if denominator == 0:
        return None
    return float(numerator) / float(denominator)


def project_scenario(
    base_df: pd.DataFrame,
    result_df: pd.DataFrame,
    config: TemporalConfig,
    metrics: list[MetricDefinition],
) -> pd.DataFrame:
    """Return entity-period base/scenario/delta data.

    The calendar is monthly and half-open (``[start, end)``). Recurring values
    use actual-day proration, one-time values occur in the period containing
    their explicit effect date, and stocks represent the last civil day of a
    period. Entity keys and temporal classifications are always explicit.

    Args:
        base_df: Immutable baseline entities and declared temporal values.
        result_df: Materialized scenario entities and declared temporal values.
        config: Monthly calendar, entity keys, validity columns and kinds.
        metrics: Metric declarations used for ratio recomputation and horizon
            aggregation by the caller.

    Returns:
        A long dataframe with entity keys, ``period_start``, and
        ``<metric>_base``, ``<metric>_scenario`` and ``<metric>_delta`` columns.

    Raises:
        ValueError: If dates, keys, values, classifications or ratio
            components are ambiguous or invalid.
    """
    if not config.entity_key:
        raise ValueError("DUPLICATE_KEY: temporal projection requires a non-empty entity_key")
    if not config.column_kinds:
        raise ValueError("INVALID_DOMAIN: temporal projection requires explicit column_kinds")
    if config.effective_from is None and not config.assume_active_for_horizon:
        raise ValueError("INVALID_DOMAIN: effective_from is required unless assume_active_for_horizon is true")

    base = _prepare_frame(base_df, config, "base")
    scenario = _prepare_frame(result_df, config, "scenario")
    metric_names = [definition.name for definition in metrics]
    if len(metric_names) != len(set(metric_names)):
        raise ValueError("INVALID_DOMAIN: temporal metric names must be unique")

    ratio_metrics = [definition for definition in metrics if definition.horizon_aggregation == "ratio_of_sums"]
    for definition in ratio_metrics:
        missing = {definition.numerator, definition.denominator} - set(config.column_kinds)
        if missing:
            raise ValueError(
                f"UNKNOWN_COLUMN: ratio metric '{definition.name}' has unclassified components {sorted(missing)}"
            )

    periods = pd.date_range(config.start, config.end, freq=config.frequency, inclusive="left")
    entities = sorted(set(base) | set(scenario), key=lambda values: tuple(str(value) for value in values))
    rows: list[dict[str, Any]] = []
    for entity in entities:
        for period_start in periods:
            period_end = period_start + pd.offsets.MonthBegin(1)
            output: dict[str, Any] = dict(zip(config.entity_key, entity, strict=True))
            output["period_start"] = period_start
            for column, kind in config.column_kinds.items():
                base_value = _period_value(base.get(entity), column, kind, period_start, period_end, config)
                scenario_value = _period_value(scenario.get(entity), column, kind, period_start, period_end, config)
                output[f"{column}_base"] = base_value
                output[f"{column}_scenario"] = scenario_value
                output[f"{column}_delta"] = scenario_value - base_value
            for definition in ratio_metrics:
                base_value = _ratio_value(output, definition, "base")
                scenario_value = _ratio_value(output, definition, "scenario")
                output[f"{definition.name}_base"] = base_value
                output[f"{definition.name}_scenario"] = scenario_value
                output[f"{definition.name}_delta"] = (
                    None if base_value is None or scenario_value is None else scenario_value - base_value
                )
            rows.append(output)

    value_columns: list[str] = []
    projected_names = list(config.column_kinds) + [definition.name for definition in ratio_metrics]
    for name in projected_names:
        value_columns.extend((f"{name}_base", f"{name}_scenario", f"{name}_delta"))
    return pd.DataFrame(rows, columns=[*config.entity_key, "period_start", *value_columns])
