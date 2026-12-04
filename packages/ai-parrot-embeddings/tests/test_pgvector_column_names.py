"""Caller-named PgVector columns must be plain identifiers."""

from __future__ import annotations

import pytest

from parrot.stores.postgres import _literal_column_for


def test_plain_identifier_builds_a_labelled_column() -> None:
    """A normal column name is quoted and labelled with itself."""
    assert _literal_column_for("source_url").name == "source_url"


@pytest.mark.parametrize("name", ['id" || (SELECT current_user) || "id', "a b", "1col", "col;", "col\n", "", None, 3])
def test_non_identifier_column_names_are_rejected(name: object) -> None:
    """Anything that is not a plain identifier never reaches literal SQL."""
    with pytest.raises(ValueError, match="Invalid column name"):
        _literal_column_for(name)
