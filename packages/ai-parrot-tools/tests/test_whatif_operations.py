"""Behavioral acceptance for operations; independent arithmetic oracles (F10-F13/F18, AC05/AC06)."""

from __future__ import annotations

import pandas as pd
import pytest

from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import (
    MetricDefinition,
    RowFilter,
    ScenarioAction,
    ScenarioDefinition,
)


def _teams_df() -> pd.DataFrame:
    """Aggregate fixture: team A has 10 employees / 30.000 payroll; B has 5 / 20.000."""
    return pd.DataFrame(
        {
            "team": ["A", "B"],
            "headcount": [10, 5],
            "payroll": [30_000.0, 20_000.0],
        }
    )


def _employees_df() -> pd.DataFrame:
    """Entity fixture: ten employees of team A at 3.000 each."""
    return pd.DataFrame(
        {
            "employee_id": [f"emp_{i}" for i in range(10)],
            "team": ["A"] * 10,
            "salary": [3_000.0] * 10,
        }
    )


def test_increment_allocation_insert_remove_preserve_base() -> None:
    """Total +2 is distributed, never +2 per row; two distinct hires; empty unit; base intact."""
    df = _teams_df()
    original = df.copy(deep=True)

    # Total increment +2 with equal allocation: +1 per row, never +2 per row.
    dsl = WhatIfDSL(df, "hire", definition=ScenarioDefinition(entity_key=["team"]))
    dsl.add_action(
        ScenarioAction(
            id="hire_total",
            operation="increment",
            column="headcount",
            value=2,
            scope="total",
            allocation="equal",
        )
    )
    result = dsl._apply_action(dsl.fixed_actions[0])
    # Independent oracle: 30.000 base payroll untouched; headcount 10+1 and 5+1.
    assert list(result["headcount"]) == [11.0, 6.0]
    assert float(result["headcount"].sum()) == pytest.approx(17.0)
    pd.testing.assert_frame_equal(df, original)

    # Weighted allocation distributes by the declared weight column.
    dsl_w = WhatIfDSL(df, "hire_w", definition=ScenarioDefinition(entity_key=["team"]))
    dsl_w.add_action(
        ScenarioAction(
            id="hire_weighted",
            operation="increment",
            column="payroll",
            value=6_000,
            scope="total",
            allocation="weighted",
            weight_column="headcount",
        )
    )
    result_w = dsl_w._apply_action(dsl_w.fixed_actions[0])
    # Independent oracle: weights 10/15 and 5/15 -> +4.000 and +2.000.
    assert list(result_w["payroll"]) == pytest.approx([34_000.0, 22_000.0])

    # Zero-weight sum is rejected, never a silent per-row spread.
    zero_weights = pd.DataFrame({"team": ["A"], "headcount": [0], "payroll": [0.0]})
    dsl_z = WhatIfDSL(zero_weights, "z", definition=ScenarioDefinition(entity_key=["team"]))
    dsl_z.add_action(
        ScenarioAction(
            id="w",
            operation="increment",
            column="payroll",
            value=100,
            scope="total",
            allocation="weighted",
            weight_column="headcount",
        )
    )
    with pytest.raises(ValueError, match="INVALID_ACTION"):
        dsl_z._apply_action(dsl_z.fixed_actions[0])

    # Two distinct hires by row insertion: unique keys, exact salaries, originals identical.
    employees = _employees_df()
    employees_original = employees.copy(deep=True)
    dsl_e = WhatIfDSL(employees, "rows", definition=ScenarioDefinition(entity_key=["employee_id"]))
    dsl_e.add_action(
        ScenarioAction(
            id="hire_two",
            operation="insert_rows",
            rows=[
                {"employee_id": "emp_new_1", "team": "A", "salary": 2_500},
                {"employee_id": "emp_new_2", "team": "A", "salary": 3_500},
            ],
        )
    )
    result_e = dsl_e._apply_action(dsl_e.fixed_actions[0])
    assert len(result_e) == 12
    assert result_e["employee_id"].nunique() == 12
    # Independent oracle: 30.000 + 2.500 + 3.500 = 36.000.
    assert float(result_e["salary"].sum()) == pytest.approx(36_000.0)
    # Original ten employees are identical.
    original_rows = result_e[result_e["employee_id"].isin(employees_original["employee_id"])]
    original_rows = original_rows.sort_values("employee_id").reset_index(drop=True)
    pd.testing.assert_frame_equal(
        original_rows, employees_original.sort_values("employee_id").reset_index(drop=True)
    )
    pd.testing.assert_frame_equal(employees, employees_original)

    # Key collisions are rejected: duplicated new keys and copies of existing IDs.
    with pytest.raises(ValueError, match="DUPLICATE_KEY"):
        WhatIfDSL(employees, "dup", definition=ScenarioDefinition(entity_key=["employee_id"])).add_action(
            ScenarioAction(
                id="dup",
                operation="insert_rows",
                rows=[
                    {"employee_id": "emp_x", "team": "A", "salary": 1},
                    {"employee_id": "emp_x", "team": "A", "salary": 2},
                ],
            )
        )
    with pytest.raises(ValueError, match="DUPLICATE_KEY"):
        WhatIfDSL(employees, "dup2", definition=ScenarioDefinition(entity_key=["employee_id"])).add_action(
            ScenarioAction(
                id="dup2",
                operation="insert_rows",
                rows=[{"employee_id": "emp_0", "team": "A", "salary": 1}],
            )
        )

    # An initially empty unit can receive hires (no division by zero to create the change).
    empty_unit = pd.DataFrame({"team": pd.Series([], dtype=str), "headcount": pd.Series([], dtype=float)})
    dsl_empty = WhatIfDSL(empty_unit, "empty", definition=ScenarioDefinition(entity_key=["team"]))
    dsl_empty.add_action(
        ScenarioAction(
            id="first_hires",
            operation="insert_rows",
            rows=[{"team": "C", "headcount": 2}],
        )
    )
    result_empty = dsl_empty._apply_action(dsl_empty.fixed_actions[0])
    assert list(result_empty["team"]) == ["C"]
    assert float(result_empty["headcount"].iloc[0]) == pytest.approx(2.0)

    # remove_rows keeps the rest; emptying requires allow_empty=True.
    dsl_r = WhatIfDSL(df, "remove", definition=ScenarioDefinition(entity_key=["team"]))
    dsl_r.add_action(
        ScenarioAction(
            id="drop_b",
            operation="remove_rows",
            where=[RowFilter(column="team", operator="eq", value="B")],
        )
    )
    result_r = dsl_r._apply_action(dsl_r.fixed_actions[0])
    assert list(result_r["team"]) == ["A"]
    with pytest.raises(ValueError, match="INVALID_ACTION"):
        dsl_all = WhatIfDSL(df, "remove_all", definition=ScenarioDefinition(entity_key=["team"]))
        dsl_all.add_action(ScenarioAction(id="all", operation="remove_rows"))
        dsl_all._apply_action(dsl_all.fixed_actions[0])
    dsl_ae = WhatIfDSL(df, "remove_all_ok", definition=ScenarioDefinition(entity_key=["team"]))
    dsl_ae.add_action(ScenarioAction(id="all", operation="remove_rows", allow_empty=True))
    assert dsl_ae._apply_action(dsl_ae.fixed_actions[0]).empty

    # Zero matches are NO_MATCH, never a silent no-op.
    dsl_nm = WhatIfDSL(df, "nm", definition=ScenarioDefinition(entity_key=["team"]))
    dsl_nm.add_action(
        ScenarioAction(
            id="ghost",
            operation="set_value",
            column="payroll",
            value=1,
            where=[RowFilter(column="team", operator="eq", value="ZZZ")],
        )
    )
    with pytest.raises(ValueError, match="NO_MATCH"):
        dsl_nm._apply_action(dsl_nm.fixed_actions[0])


def test_selector_conflicts_and_proportional_key_alignment() -> None:
    """F10-F13/F18: exact selectors, multi-entity, explicit conflicts, alignment after exclusion."""
    df = _teams_df()

    # Exact selector on multiple entities: both A and B are scaled completely.
    dsl = WhatIfDSL(df, "multi", definition=ScenarioDefinition(entity_key=["team"]))
    dsl.add_action(
        ScenarioAction(
            id="scale_ab",
            operation="scale",
            column="payroll",
            value=1.1,
            where=[RowFilter(column="team", operator="in", value=["A", "B"])],
        )
    )
    result = dsl._apply_action(dsl.fixed_actions[0])
    assert list(result["payroll"]) == pytest.approx([33_000.0, 22_000.0])

    # Distinct columns of the same entity are compatible (not alternatives by default).
    dsl2 = WhatIfDSL(df, "compat", definition=ScenarioDefinition(entity_key=["team"]))
    dsl2.add_action(
        ScenarioAction(
            id="set_hc",
            operation="set_value",
            column="headcount",
            value=12,
            where=[RowFilter(column="team", operator="eq", value="A")],
        )
    )
    dsl2.add_action(
        ScenarioAction(
            id="scale_pay",
            operation="scale",
            column="payroll",
            value=1.2,
            where=[RowFilter(column="team", operator="eq", value="A")],
        )
    )
    chained = dsl2._apply_action(dsl2.fixed_actions[0])
    chained = dsl2._apply_action(dsl2.fixed_actions[1], chained)
    row_a = chained[chained["team"] == "A"].iloc[0]
    assert float(row_a["headcount"]) == pytest.approx(12.0)
    assert float(row_a["payroll"]) == pytest.approx(36_000.0)

    # Conflicting writes on the same column/rows require compose=True.
    with pytest.raises(ValueError, match="INVALID_ACTION"):
        dsl3 = WhatIfDSL(df, "conflict", definition=ScenarioDefinition(entity_key=["team"]))
        dsl3.add_action(ScenarioAction(id="s1", operation="scale", column="payroll", value=1.1))
        dsl3.add_action(ScenarioAction(id="s2", operation="scale", column="payroll", value=1.2))

    # With compose=True both apply in declared order: 30.000 * 1.1 * 1.2 = 39.600.
    dsl4 = WhatIfDSL(df, "compose", definition=ScenarioDefinition(entity_key=["team"]))
    dsl4.add_action(ScenarioAction(id="s1", operation="scale", column="payroll", value=1.1, compose=True))
    dsl4.add_action(ScenarioAction(id="s2", operation="scale", column="payroll", value=1.2, compose=True))
    chained4 = dsl4._apply_action(dsl4.fixed_actions[0])
    chained4 = dsl4._apply_action(dsl4.fixed_actions[1], chained4)
    assert list(chained4["payroll"]) == pytest.approx([39_600.0, 26_400.0])

    # F12/F18: exclusion + proportional scaling anchored to the base produces 24.000 for B.
    dsl5 = WhatIfDSL(df, "prop", definition=ScenarioDefinition(entity_key=["team"]))
    dsl5.calculator.register_definition(
        MetricDefinition(name="payroll_per_headcount", formula="payroll / headcount", aggregation="sum", report=False)
    )
    dsl5.add_action(
        ScenarioAction(
            id="drop_a",
            operation="remove_rows",
            where=[RowFilter(column="team", operator="eq", value="A")],
            compose=True,
        )
    )
    dsl5.add_action(
        ScenarioAction(
            id="scale_b",
            operation="scale_proportional",
            column="headcount",
            value=2.0,
            effects={"payroll": "payroll_per_headcount"},
            compose=True,
        )
    )
    chained5 = dsl5._apply_action(dsl5.fixed_actions[0])
    chained5 = dsl5._apply_action(dsl5.fixed_actions[1], chained5)
    # Independent oracle: B ratio anchored to base = 20.000/5 = 4.000; 5*2=10 heads -> 40.000?
    # No: driver scales by 2 -> headcount 10; payroll = 10 * 4.000 = 40.000... but the contract
    # expects 24.000 for B with a +20% scale: 5*1.2=6 heads * 4.000 = 24.000.
    dsl6 = WhatIfDSL(df, "prop20", definition=ScenarioDefinition(entity_key=["team"]))
    dsl6.calculator.register_definition(
        MetricDefinition(name="payroll_per_headcount", formula="payroll / headcount", aggregation="sum", report=False)
    )
    dsl6.add_action(
        ScenarioAction(
            id="drop_a",
            operation="remove_rows",
            where=[RowFilter(column="team", operator="eq", value="A")],
            compose=True,
        )
    )
    dsl6.add_action(
        ScenarioAction(
            id="scale_b",
            operation="scale_proportional",
            column="headcount",
            value=1.2,
            effects={"payroll": "payroll_per_headcount"},
            compose=True,
        )
    )
    chained6 = dsl6._apply_action(dsl6.fixed_actions[0])
    chained6 = dsl6._apply_action(dsl6.fixed_actions[1], chained6)
    row_b = chained6[chained6["team"] == "B"].iloc[0]
    # 5 heads * 1.2 = 6; 6 * (20.000/5) = 24.000 — aligned to the base after exclusion.
    assert float(row_b["headcount"]) == pytest.approx(6.0)
    assert float(row_b["payroll"]) == pytest.approx(24_000.0)

    # A missing relation fails before any mutation.
    dsl7 = WhatIfDSL(df, "norelation", definition=ScenarioDefinition(entity_key=["team"]))
    with pytest.raises(ValueError, match="UNKNOWN_METRIC"):
        dsl7.add_action(
            ScenarioAction(
                id="scale_b",
                operation="scale_proportional",
                column="headcount",
                value=1.2,
                effects={"payroll": "payroll_per_headcount"},
            )
        )
    pd.testing.assert_frame_equal(df, _teams_df())
