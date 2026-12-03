"""Coverage for the client-supplied search argument sanitizer."""

from __future__ import annotations

import pytest
from aiohttp import web

from parrot.handlers.client_input import sanitize_search_kwargs, sanitize_search_params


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
        "source",
    ],
)
def test_unsafe_metadata_filters_are_rejected_not_dropped(filters: object) -> None:
    """Dropping a filter would widen the search, so the request fails instead."""
    with pytest.raises(web.HTTPBadRequest):
        sanitize_search_kwargs({"metadata_filters": filters})


@pytest.mark.parametrize(
    "data",
    [
        {"score_threshold": "1 OR TRUE) --"},
        {"score_threshold": float("nan")},
        {"limit": "1; DROP TABLE x"},
        {"limit": 0},
        {"limit": True},
        {"ensemble_config": {"final_limit": "all"}},
        {"search_kwargs": {"k": "many"}},
    ],
)
def test_injectable_or_malformed_search_params_are_rejected(data: dict) -> None:
    """Numeric search arguments never carry text into a store query."""
    with pytest.raises(web.HTTPBadRequest):
        sanitize_search_params(data)


def test_search_params_are_coerced_bounded_and_defaults_restored() -> None:
    """Numeric strings are coerced, sizes capped and null values removed."""
    data = {
        "prompt": "kept",
        "limit": "1000000",
        "score_threshold": "0.5",
        "ensemble_config": {"final_limit": 10**9, "rerank_method": "rrf"},
        "search_kwargs": {"fetch_k": 10**9, "lambda_mult": 0.5, "table": "x"},
    }

    sanitize_search_params(data)

    assert data == {
        "prompt": "kept",
        "limit": 100,
        "score_threshold": 0.5,
        "ensemble_config": {"final_limit": 100, "rerank_method": "rrf"},
        "search_kwargs": {"fetch_k": 500, "lambda_mult": 0.5},
    }
    empty = {"limit": None, "search_kwargs": {"table": "x"}}
    sanitize_search_params(empty)
    assert empty == {}
