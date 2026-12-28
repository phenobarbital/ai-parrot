"""Semantic worker cleanup under the FEAT-1046 borrow and lease lifecycle."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.tools.pythonpandas import PythonPandasTool


def _tool() -> PythonPandasTool:
    """Return a tool carrying only the state the semantic cleanup paths read."""
    tool = object.__new__(PythonPandasTool)
    tool.logger = MagicMock()
    tool._execution_mode = "worker"
    tool._session_id = "session"
    tool._repl_lease_handle = None
    tool._pending_worker_reset = False
    return tool


@pytest.mark.asyncio
async def test_semantic_reset_returns_its_borrow(monkeypatch: pytest.MonkeyPatch) -> None:
    """A reset must release the worker it acquired, or the pool can never retire it."""
    tool = _tool()
    tool._worker_pool = MagicMock(release=AsyncMock())
    for name in ("_clear_semantic_worker_state", "reset_environment", "_seed_semantic_dataframes"):
        monkeypatch.setattr(tool, name, MagicMock())
    monkeypatch.setattr(tool, "_get_worker_handle", AsyncMock(return_value=object()))

    assert await tool._reset_semantic_worker() is True
    tool._worker_pool.release.assert_awaited_once_with("session")


def test_dropping_a_leased_semantic_worker_retires_the_lease() -> None:
    """A leased worker that cannot be trusted must not serve the next call of the turn."""
    tool = _tool()
    tool._repl_lease_handle = object()

    tool._drop_semantic_worker_references()

    assert tool._pending_worker_reset is True
    assert tool._repl_lease_uncertain is True


def test_dropping_an_unleased_semantic_worker_needs_no_reset() -> None:
    """Without a lease, forgetting the private pool is enough."""
    tool = _tool()

    tool._drop_semantic_worker_references()

    assert tool._worker_pool is None
    assert tool._pending_worker_reset is False
