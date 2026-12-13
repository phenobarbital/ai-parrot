"""Behavioral acceptance for contracts; complete bounded cases before delivery.

M1 contract tests (F08/F09, AC01/AC02/AC19): reject unknown operations,
extra keys, NaN/Inf, negative limits, invalid domains and partially valid
batches; legacy WhatIfAction and canonical ScenarioAction normalize
identically; curated references are JSON-only.
"""
from __future__ import annotations

import math

import pandas as pd
import pytest
from pydantic import ValidationError

from parrot_tools.whatif import WhatIfAction
from parrot_tools.whatif_models import (
    DecisionVariable,
    ExecutionLimits,
    MetricDefinition,
    PythonTransformRef,
    RowFilter,
    ScenarioAction,
    ScenarioDefinition,
    ScenarioSummary,
    TransformParameterBinding,
    TransformParameterDomain,
)


def test_canonical_and_legacy_actions_validate_identically() -> None:
    """A legacy WhatIfAction and the equivalent canonical dict produce the
    same ScenarioAction; model and dict inputs are indistinguishable (AC02)."""
    legacy = WhatIfAction(
        type="set_value",
        target="payroll",
        parameters={"value": 3000},
    )
    canonical = legacy.to_scenario_action()
    from_dict = ScenarioAction.model_validate(
        {
            "id": "set_payroll",
            "operation": "set_value",
            "column": "payroll",
            "value": 3000,
        }
    )
    assert canonical.operation == from_dict.operation == "set_value"
    assert canonical.column == from_dict.column == "payroll"
    assert canonical.value == from_dict.value == 3000

    legacy_exclude = WhatIfAction(
        type="exclude_values",
        target="region",
        parameters={"values": ["North"]},
    )
    canonical_exclude = legacy_exclude.to_scenario_action()
    assert canonical_exclude.operation == "remove_rows"
    assert len(canonical_exclude.where) == 1
    assert canonical_exclude.where[0].column == "region"
    assert canonical_exclude.where[0].operator == "in"
    assert canonical_exclude.where[0].value == ["North"]

    # A fixed percentage adjust normalizes once to a multiplier.
    legacy_adjust = WhatIfAction(
        type="adjust_metric",
        target="payroll",
        parameters={"min_pct": 10, "max_pct": 10},
    )
    canonical_adjust = legacy_adjust.to_scenario_action()
    assert canonical_adjust.operation == "scale"
    assert canonical_adjust.value == pytest.approx(1.1)

    # JSON-string parameters normalize identically to dict parameters.
    legacy_json = WhatIfAction(
        type="set_value",
        target="payroll",
        parameters='{"value": 3000}',
    )
    assert legacy_json.to_scenario_action().value == 3000


def test_invalid_operation_json_fields_and_domains_rejected() -> None:
    """Unknown operations, extra keys, NaN/Inf, negative limits, invalid
    domains and partially valid batches are rejected with an error and no
    mutation (F08/F09, AC01)."""
    # Unknown operation type.
    with pytest.raises(ValueError, match="UNKNOWN_OPERATION"):
        WhatIfAction(type="hire_employees", target="payroll", parameters={}).to_scenario_action()

    # Unknown parameter keys are never silently ignored.
    with pytest.raises(ValueError, match="UNSUPPORTED_PARAMETER"):
        WhatIfAction(
            type="set_value", target="payroll", parameters={"value": 1, "bogus": 2}
        ).to_scenario_action()

    # Malformed JSON parameters never become an empty object.
    with pytest.raises(ValueError):
        WhatIfAction(type="set_value", target="payroll", parameters="{not json").to_scenario_action()

    # Extra keys on canonical models are forbidden.
    with pytest.raises(ValidationError):
        ScenarioAction.model_validate(
            {"id": "a", "operation": "set_value", "column": "c", "value": 1, "extra": 1}
        )

    # NaN/Inf values are rejected.
    with pytest.raises(ValidationError):
        ScenarioAction.model_validate(
            {"id": "a", "operation": "set_value", "column": "c", "value": math.nan}
        )
    with pytest.raises(ValidationError):
        ScenarioAction.model_validate(
            {"id": "a", "operation": "scale", "column": "c", "value": math.inf}
        )

    # Negative limits and invalid domains are rejected.
    with pytest.raises(ValidationError):
        ExecutionLimits(max_evaluations=-1)
    with pytest.raises(ValidationError):
        ExecutionLimits(timeout_s=0)
    with pytest.raises(ValidationError):
        TransformParameterDomain(domain="integer", lower=0.5, upper=5)
    with pytest.raises(ValidationError):
        TransformParameterDomain(domain="real", lower=5, upper=1)
    with pytest.raises(ValidationError):
        TransformParameterDomain(domain="real", lower=0, upper=1, step=0)

    # RowFilter arity per operator.
    with pytest.raises(ValidationError):
        RowFilter(column="c", operator="in", value="scalar")
    with pytest.raises(ValidationError):
        RowFilter(column="c", operator="eq", value=[1, 2])
    with pytest.raises(ValidationError):
        RowFilter(column="c", operator="is_null", value=1)

    # A partially valid batch invalidates the whole definition.
    with pytest.raises(ValidationError):
        ScenarioDefinition.model_validate(
            {
                "actions": [
                    {"id": "ok", "operation": "set_value", "column": "c", "value": 1},
                    {"id": "bad", "operation": "set_value", "column": "c"},
                ]
            }
        )

    # Metric aggregation requirements.
    with pytest.raises(ValidationError):
        MetricDefinition(name="m", aggregation="ratio_of_sums")
    with pytest.raises(ValidationError):
        MetricDefinition(name="m", aggregation="weighted_mean")

    # Decision requires at least one binding and integral integer domains.
    with pytest.raises(ValidationError):
        DecisionVariable(id="d", domain="integer", lower=0, upper=5)
    with pytest.raises(ValidationError):
        DecisionVariable(
            id="d",
            domain="integer",
            lower=0,
            upper=5,
            bindings=[{"action_id": "a", "coefficient": 1}],
            transform_bindings=[
                TransformParameterBinding(variable_id="d", action_id="a", parameter="count"),
                TransformParameterBinding(variable_id="d", action_id="a", parameter="count"),
            ],
        )


def test_curated_references_and_bindings_are_json_only() -> None:
    """python_transform references a host-registered function by name/version
    with typed JSON params; no payload can carry source code, import paths or
    choose the digest (AC19)."""
    ref = PythonTransformRef(
        transformer="payroll.add_employees",
        version="1",
        params={"count": 2, "monthly_salary": 3000},
    )
    action = ScenarioAction(
        id="hire",
        operation="python_transform",
        python=ref,
    )
    assert action.python.transformer == "payroll.add_employees"
    assert action.python.output == "result"

    # Legacy normalization of the same reference.
    legacy = WhatIfAction(
        type="python_transform",
        target="payroll.add_employees",
        parameters={"version": "1", "params": {"count": 2}},
    )
    canonical = legacy.to_scenario_action()
    assert canonical.operation == "python_transform"
    assert canonical.python.transformer == "payroll.add_employees"
    assert canonical.python.params == {"count": 2}

    # Empty names/versions are rejected.
    with pytest.raises(ValidationError):
        PythonTransformRef(transformer="", version="1")
    with pytest.raises(ValidationError):
        PythonTransformRef(transformer="t", version=" ")

    # Params carrying code/path/digest keys are rejected.
    for bad_key in ("code", "source", "path", "module", "import", "callable", "digest", "code_digest"):
        with pytest.raises(ValidationError):
            PythonTransformRef(transformer="t", version="1", params={bad_key: "x"})

    # Non-finite params are rejected.
    with pytest.raises(ValidationError):
        PythonTransformRef(transformer="t", version="1", params={"x": math.nan})

    # python_transform rejects tabular-only fields (where/column/value/rows/
    # effects/allocation/group_by must be empty).
    with pytest.raises(ValidationError):
        ScenarioAction(
            id="hire",
            operation="python_transform",
            python=ref,
            column="payroll",
        )
    with pytest.raises(ValidationError):
        ScenarioAction(
            id="hire",
            operation="python_transform",
            python=ref,
            where=[RowFilter(column="region", operator="eq", value="North")],
        )

    # A python reference on a non-python_transform operation is rejected.
    with pytest.raises(ValidationError):
        ScenarioAction(
            id="bad",
            operation="set_value",
            column="c",
            value=1,
            python=ref,
        )

    # ScenarioSummary stays JSON-safe: no NaN/Inf, no dataframes.
    summary = ScenarioSummary(
        scenario_id="sc_1",
        run_id="run_1",
        metrics={"payroll": {"baseline": 30000.0, "value": 36000.0, "change": 6000.0, "pct_change": 20.0}},
    )
    dumped = summary.model_dump(mode="json")
    assert dumped["metrics"]["payroll"]["value"] == 36000.0
    with pytest.raises(ValidationError):
        ScenarioSummary(
            scenario_id="sc_1",
            run_id="run_1",
            metrics={"payroll": {"value": math.inf}},
        )
    with pytest.raises(ValidationError):
        ScenarioSummary(
            scenario_id="sc_1",
            run_id="run_1",
            assumptions={"frame": pd.DataFrame({"a": [1]})},
        )
