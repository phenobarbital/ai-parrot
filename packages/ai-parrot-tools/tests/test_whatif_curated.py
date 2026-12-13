"""Behavioral acceptance for curated transforms; real A2UI registry, independent oracles (AC19/AC20)."""

from __future__ import annotations

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif import CuratedTransformRegistration, WhatIfDSL
from parrot_tools.whatif_models import (
    PythonTransformRef,
    ScenarioAction,
    ScenarioDefinition,
    TransformParameterDomain,
)

DIGEST = "a" * 64


class HireParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float


def _payroll_df() -> pd.DataFrame:
    """Ten employees at 3.000 monthly salary each."""
    return pd.DataFrame(
        {
            "employee_id": [f"emp_{i}" for i in range(10)],
            "team": ["A"] * 10,
            "salary": [3_000.0] * 10,
        }
    )


def _add_employees(inputs, params):
    """Synthetic curated hiring function: append ``count`` rows at ``monthly_salary``."""
    frame = inputs["payroll"].copy()
    rows = {
        "employee_id": [f"new_{i}" for i in range(params["count"])],
        "team": ["A"] * params["count"],
        "salary": [params["monthly_salary"]] * params["count"],
    }
    return {"result": pd.concat([frame, pd.DataFrame(rows)], ignore_index=True)}


def _catalog(func=None) -> dict[str, CuratedTransformRegistration]:
    registry = TransformerRegistry()
    registered = registry.register(
        "payroll.add_employees",
        func or _add_employees,
        requires_columns={"payroll": ["employee_id", "salary"]},
        description="Add employees to payroll",
    )
    return {
        "payroll.add_employees": CuratedTransformRegistration(
            registered=registered,
            version="1",
            code_digest=DIGEST,
            params_model=HireParams,
            writes_columns=frozenset(),
            output_dtypes={},
            changes_rows=True,
            optimizable_params={
                "count": TransformParameterDomain(domain="integer", lower=0, upper=5, step=1)
            },
        )
    }


def _hire_action(count=2, salary=3000, version="1", name="payroll.add_employees") -> ScenarioAction:
    return ScenarioAction(
        id="hire",
        operation="python_transform",
        python=PythonTransformRef(
            transformer=name,
            version=version,
            input_alias="payroll",
            output="result",
            params={"count": count, "monthly_salary": salary},
        ),
    )


def test_curated_params_and_references_validate_without_execution() -> None:
    """Reject bad refs/params/aliases without invoking the function; discovery exposes no code."""
    calls = []

    def spy(inputs, params):
        calls.append(1)
        return _add_employees(inputs, params)

    catalog = _catalog(spy)
    df = _payroll_df()

    # Discovery payload: name/version/digest/schema/effects; never callables or code.
    described = catalog["payroll.add_employees"].describe()
    assert described["name"] == "payroll.add_employees"
    assert described["version"] == "1"
    assert described["code_digest"] == DIGEST
    assert described["changes_rows"] is True
    assert "count" in described["params_schema"].get("properties", {})
    assert not callable(described["params_schema"])
    assert "func" not in described and "registered" not in described

    # Valid reference validates at add_action time without executing the function.
    dsl = WhatIfDSL(
        df, "curated", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
    )
    dsl.add_action(_hire_action())
    assert calls == []

    # Unknown name and unauthorized name produce the same TRANSFORM_NOT_AVAILABLE.
    with pytest.raises(ValueError, match="TRANSFORM_NOT_AVAILABLE"):
        WhatIfDSL(
            df, "x", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
        ).add_action(_hire_action(name="payroll.unknown"))
    with pytest.raises(ValueError, match="TRANSFORM_NOT_AVAILABLE"):
        WhatIfDSL(
            df, "x", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms={}
        ).add_action(_hire_action())

    # Wrong version is a version mismatch; a retired version never falls back.
    with pytest.raises(ValueError, match="TRANSFORM_VERSION_MISMATCH"):
        WhatIfDSL(
            df, "x", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
        ).add_action(_hire_action(version="2"))

    # Extra params, wrong types (strict) and missing required params are rejected.
    with pytest.raises(ValueError, match="TRANSFORM_INVALID_PARAMS"):
        WhatIfDSL(
            df, "x", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
        ).add_action(
            ScenarioAction(
                id="hire",
                operation="python_transform",
                python=PythonTransformRef(
                    transformer="payroll.add_employees",
                    version="1",
                    input_alias="payroll",
                    params={"count": 2, "monthly_salary": 3000, "bogus": 1},
                ),
            )
        )
    with pytest.raises(ValueError, match="TRANSFORM_INVALID_PARAMS"):
        WhatIfDSL(
            df, "x", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
        ).add_action(
            ScenarioAction(
                id="hire",
                operation="python_transform",
                python=PythonTransformRef(
                    transformer="payroll.add_employees",
                    version="1",
                    input_alias="payroll",
                    params={"count": "two", "monthly_salary": 3000},
                ),
            )
        )

    # Missing required columns for the declared alias fail before execution.
    with pytest.raises(ValueError, match="UNKNOWN_COLUMN"):
        WhatIfDSL(
            df[["team"]],
            "x",
            definition=ScenarioDefinition(entity_key=["team"]),
            transforms=catalog,
        ).add_action(_hire_action())

    # Nothing executed during any validation above.
    assert calls == []

    # Host policy validation: bad digest, non-forbid params model, unknown optimizable param.
    registry = TransformerRegistry()
    registered = registry.register("t", _add_employees)
    with pytest.raises(ValueError, match="INVALID_TRANSFORM_CONFIG"):
        CuratedTransformRegistration(
            registered=registered, version="1", code_digest="not-a-digest", params_model=HireParams
        )

    class OpenParams(BaseModel):
        count: int

    with pytest.raises(ValueError, match="INVALID_TRANSFORM_CONFIG"):
        CuratedTransformRegistration(
            registered=registered, version="1", code_digest=DIGEST, params_model=OpenParams
        )
    with pytest.raises(ValueError, match="INVALID_TRANSFORM_CONFIG"):
        CuratedTransformRegistration(
            registered=registered,
            version="1",
            code_digest=DIGEST,
            params_model=HireParams,
            optimizable_params={"ghost": TransformParameterDomain(domain="integer", lower=0, upper=1)},
        )


def test_curated_output_effects_limits_and_atomicity() -> None:
    """12 employees/36.000/delta 6.000; baseline intact; failures and invalid output discard the batch."""
    df = _payroll_df()
    original = df.copy(deep=True)
    catalog = _catalog()

    dsl = WhatIfDSL(
        df, "hire", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
    )
    dsl.add_action(_hire_action(count=2, salary=3000))
    result = dsl._apply_action(dsl.fixed_actions[0])
    # AC20 oracle: 12 unique employees, payroll 36.000, delta 6.000, base intact.
    assert len(result) == 12
    assert result["employee_id"].nunique() == 12
    assert float(result["salary"].sum()) == pytest.approx(36_000.0)
    assert float(result["salary"].sum() - original["salary"].sum()) == pytest.approx(6_000.0)
    pd.testing.assert_frame_equal(df, original)

    # A function mutating its input then failing leaves the baseline intact.
    def mutating_failure(inputs, params):
        inputs["payroll"].loc[0, "salary"] = -1
        raise RuntimeError("boom")

    failing = _catalog(mutating_failure)
    dsl_f = WhatIfDSL(
        df, "fail", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=failing
    )
    dsl_f.add_action(_hire_action())
    with pytest.raises(ValueError, match="TRANSFORM_FAILED"):
        dsl_f._apply_action(dsl_f.fixed_actions[0])
    pd.testing.assert_frame_equal(df, original)

    # Output missing the selected key / not a DataFrame is rejected.
    def wrong_key(inputs, params):
        return {"other": inputs["payroll"]}

    dsl_k = WhatIfDSL(
        df, "k", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=_catalog(wrong_key)
    )
    dsl_k.add_action(_hire_action())
    with pytest.raises(ValueError, match="TRANSFORM_INVALID_OUTPUT"):
        dsl_k._apply_action(dsl_k.fixed_actions[0])

    # Undeclared new columns are rejected.
    def new_column(inputs, params):
        out = _add_employees(inputs, params)["result"]
        out["bonus"] = 1.0
        return {"result": out}

    dsl_c = WhatIfDSL(
        df, "c", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=_catalog(new_column)
    )
    dsl_c.add_action(_hire_action())
    with pytest.raises(ValueError, match="TRANSFORM_INVALID_OUTPUT"):
        dsl_c._apply_action(dsl_c.fixed_actions[0])

    # Duplicated entity keys are rejected.
    def dup_keys(inputs, params):
        out = _add_employees(inputs, params)["result"]
        out.loc[0, "employee_id"] = out.loc[1, "employee_id"]
        return {"result": out}

    dsl_d = WhatIfDSL(
        df, "d", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=_catalog(dup_keys)
    )
    dsl_d.add_action(_hire_action())
    with pytest.raises(ValueError, match="DUPLICATE_KEY"):
        dsl_d._apply_action(dsl_d.fixed_actions[0])

    # Oversized output is RESOURCE_LIMIT, never truncated with head().
    def oversized(inputs, params):
        frame = inputs["payroll"]
        big = pd.concat([frame] * 200_000, ignore_index=True)
        big["employee_id"] = [f"e{i}" for i in range(len(big))]
        return {"result": big}

    dsl_o = WhatIfDSL(
        df, "o", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=_catalog(oversized)
    )
    dsl_o.add_action(_hire_action())
    with pytest.raises(ValueError, match="RESOURCE_LIMIT"):
        dsl_o._apply_action(dsl_o.fixed_actions[0])
    pd.testing.assert_frame_equal(df, original)

    # Row-changing transform conflicts with another row mutation unless composed.
    dsl_x = WhatIfDSL(
        df, "x", definition=ScenarioDefinition(entity_key=["employee_id"]), transforms=catalog
    )
    dsl_x.add_action(_hire_action())
    with pytest.raises(ValueError, match="INVALID_ACTION"):
        dsl_x.add_action(
            ScenarioAction(
                id="drop",
                operation="remove_rows",
                where=[{"column": "team", "operator": "eq", "value": "A"}],
            )
        )
