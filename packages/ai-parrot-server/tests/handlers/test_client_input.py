"""Coverage for the client-supplied search argument sanitizer."""

from __future__ import annotations

import pytest

from parrot.handlers.client_input import sanitize_search_kwargs


def test_identifier_bearing_search_arguments_are_dropped() -> None:
    """Table, schema and column selection never survive a client payload."""
    result = sanitize_search_kwargs(
        {
            "table": "other",
            "schema": "auth",
            "additional_columns": ['id" || (SELECT current_user) || "id'],
            "content_column": "password",
            "k": 5,
            "metadata_filters": {"source": "manual", "page": [1, 2], "active": True},
        }
    )

    assert result == {"k": 5, "metadata_filters": {"source": "manual", "page": [1, 2], "active": True}}


@pytest.mark.parametrize(
    "filters",
    [
        {"a == 1 || doc.b": "x"},
        {"source": "x' || true || '"},
        {"source": ['x"']},
        {"source": "x\\"},
        {"source": {"nested": "x"}},
    ],
)
def test_unsafe_metadata_filters_are_dropped(filters: dict) -> None:
    """Keys or values that could break out of a store query are removed."""
    assert sanitize_search_kwargs({"metadata_filters": filters}) is None


@pytest.mark.parametrize(
    ("value", "expected"), [(None, None), ("x", None), ({"k": "5"}, None), ({"k": 10**9}, {"k": 100})]
)
def test_search_arguments_are_type_checked_and_bounded(value: object, expected: object) -> None:
    """Non-objects and non-integer k are ignored; k is capped."""
    assert sanitize_search_kwargs(value) == expected
