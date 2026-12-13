"""Regression tests for null variable references in structured responses."""

from typing import Any

import pytest
from pydantic import ValidationError

from parrot.bots.data import PandasAgentResponse


@pytest.mark.parametrize("field", ["data_variable", "data_variables"])
@pytest.mark.parametrize("value", [None, "None", "null", " NULL ", "nOnE", "", " \t\n"])
def test_null_references_normalize_to_none(field: str, value: Any) -> None:
    """Textual nulls must never reach the stale-variable guard as names."""
    response = PandasAgentResponse.model_validate({"explanation": "No table.", field: value})

    assert getattr(response, field) is None
    assert response.model_dump()[field] is None


def test_json_response_normalizes_null_reference() -> None:
    """Reproduce the structured payload responsible for the reported warning."""
    response = PandasAgentResponse.model_validate_json('{"explanation": "No table.", "data_variable": "None"}')

    assert response.data_variable is None
    assert response.data_variables is None


@pytest.mark.parametrize("name", ["result_df", "None_df", "nullable_sales", "sales", " sales "])
def test_variable_names_are_preserved(name: str) -> None:
    """Normalization must not rewrite dataset names or aliases."""
    response = PandasAgentResponse(explanation="Table.", data_variable=name, data_variables=[name])

    assert response.data_variable == name
    assert response.data_variables == [name]


def test_mixed_variable_list_preserves_references_and_order() -> None:
    """Discard only null entries, preserving names and duplicates."""
    response = PandasAgentResponse.model_validate(
        {"explanation": "Tables.", "data_variables": ["sales", "None", None, " null ", "", "costs", "sales"]}
    )

    assert response.data_variables == ["sales", "costs", "sales"]


@pytest.mark.parametrize("value", [[], [None, "None", "null", " "], ("None",)])
def test_empty_variable_lists_normalize_to_none(value: Any) -> None:
    """A list without references represents absence of data variables."""
    response = PandasAgentResponse.model_validate({"explanation": "No table.", "data_variables": value})

    assert response.data_variables is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("data_variable", 123),
        ("data_variable", ["result_df"]),
        ("data_variables", "result_df"),
        ("data_variables", {"name": "result_df"}),
        ("data_variables", ["None", 123]),
        ("data_variables", [["None"]]),
    ],
)
def test_invalid_reference_types_still_fail_validation(field: str, value: Any) -> None:
    """Normalization must not hide malformed non-null references."""
    with pytest.raises(ValidationError):
        PandasAgentResponse.model_validate({"explanation": "Table.", field: value})
