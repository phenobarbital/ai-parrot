"""Behavioral acceptance for shared evaluation and resource bounds (AC11 task-owned portion)."""

from __future__ import annotations

import json
import resource
import statistics
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import ExecutionLimits, ScenarioAction


def _three_customers() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "customer": ["a", "b", "c"],
            "revenue": [1_000.0, 2_000.0, 1_500.0],
            "expenses": [400.0, 700.0, 500.0],
        }
    )


def _thirty_candidates() -> WhatIfDSL:
    """Three decisions (one per customer) with ten alternative percentages each."""
    dsl = WhatIfDSL(_three_customers(), "thirty")
    dsl.register_derived_metric("ebitda", "revenue - expenses")
    dsl.initialize_optimizer()
    dsl.maximize("ebitda")
    dsl.can_adjust_metric("expenses", min_pct=-30, max_pct=-3, group_by="customer")
    assert len(dsl.possible_actions) == 30
    return dsl


def test_thirty_candidates_three_decisions_evaluate_at_most_sixty_one_times() -> None:
    """Baseline + 30 + 20 + 10 candidate evaluations; objectives and constraints share each one."""
    dsl = _thirty_candidates()
    dsl.constrain_change("expenses", 60.0)
    result = dsl.solve(max_actions=5, algorithm="greedy")
    assert result.summary_cache.evaluations <= 61
    assert dsl.optimizer.evaluations <= 61
    assert len(result.actions) == 3
    for customer, before in zip("abc", (400.0, 700.0, 500.0), strict=True):
        after = float(result.result_df.loc[result.result_df["customer"] == customer, "expenses"].iloc[0])
        assert after == pytest.approx(before * 0.7)  # best candidate per decision, never compounded


def test_rendering_does_not_evaluate_again() -> None:
    """Comparison, visualization and the status verdict reuse the solver's materialization."""
    dsl = _thirty_candidates()
    result = dsl.solve(max_actions=5, algorithm="greedy")
    before = dsl.optimizer.evaluations
    first = result.compare()
    result.visualize()
    second = result.compare()
    assert dsl.optimizer.evaluations == before
    assert first["metrics"] is second["metrics"]
    assert first["status"]["optimal"] is False  # greedy never claims optimality

    # A simulation also renders without a second evaluation.
    sim = WhatIfDSL(_three_customers(), "sim").add_action(
        ScenarioAction(id="up", operation="scale", column="expenses", value=1.1)
    )
    simulated = sim.solve(mode="simulate")
    assert sim.optimizer.evaluations == 1
    simulated.compare()
    assert sim.optimizer.evaluations == 1


def _frame(rows: int) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {"revenue": rng.uniform(100, 200, rows), "expenses": rng.uniform(10, 50, rows)}
    )


def test_resource_bounds_and_scale_observations() -> None:
    """Counters and limits are the gates; timings/RSS are recorded as evidence, never thresholds."""
    with pytest.raises(ValueError, match="RESOURCE_LIMIT"):
        WhatIfDSL(_frame(50), "rows").solve(mode="simulate", limits=ExecutionLimits(max_rows=10))
    with pytest.raises(ValueError, match="RESOURCE_LIMIT"):
        WhatIfDSL(_frame(50), "bytes").solve(mode="simulate", limits=ExecutionLimits(max_input_bytes=64))

    counted = _thirty_candidates()
    capped = counted.solve(max_actions=5, algorithm="greedy", limits=ExecutionLimits(max_evaluations=5))
    assert capped.summary_cache.evaluations <= 5
    assert capped.summary_cache.execution_status == "limit_reached"
    assert capped.summary_cache.optimal is False

    observations = {}
    for rows in (1_000, 10_000, 100_000):
        frame = _frame(rows)
        timings = []
        evaluations = 0
        for _ in range(3):
            dsl = WhatIfDSL(frame, f"scale-{rows}").add_action(
                ScenarioAction(id="up", operation="scale", column="expenses", value=1.1)
            )
            started = time.perf_counter()
            result = dsl.solve(mode="simulate")
            timings.append(time.perf_counter() - started)
            evaluations = result.summary_cache.evaluations
        assert evaluations == 1  # exactly one materialization per simulation
        ordered = sorted(timings)
        observations[str(rows)] = {
            "evaluations": evaluations,
            "median_s": statistics.median(timings),
            "p95_s": ordered[-1],
            "max_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
    log_dir = Path(__file__).resolve().parents[3] / "artifacts" / "logs" / "FEAT-1021"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "whatif_performance_observations.json").write_text(json.dumps(observations, indent=2))
    except OSError:
        pass  # evidence is best-effort; the assertions above are the gate
