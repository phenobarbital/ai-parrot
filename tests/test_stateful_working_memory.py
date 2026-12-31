"""Offline driver contract checks."""

from __future__ import annotations

from types import ModuleType
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_in_process_driver_outcomes(stateful_working_memory: ModuleType) -> None:
    """Check store, drop, get and key listing without a server."""
    wm = stateful_working_memory
    toolkit = AsyncMock()
    driver = wm.InProcessDriver(toolkit)
    key = "wm_run_12_a"
    other_key = "wm_run_13_b"
    value = {"v": 17}

    toolkit.store_result.return_value = {"status": "stored"}
    await driver.store(key, value)
    toolkit.store_result.assert_awaited_once_with(key=key, data=value)
    toolkit.store_result.return_value = {"status": "not_found"}
    with pytest.raises(AssertionError, match="store_result"):
        await driver.store(key, value)

    toolkit.drop_stored.return_value = {"status": "dropped", "key": key}
    assert await driver.drop(key) is True
    toolkit.drop_stored.assert_awaited_once_with(key=key)
    toolkit.drop_stored.return_value = {"status": "not_found", "key": key}
    assert await driver.drop(key) is False
    toolkit.drop_stored.return_value = {"status": "dropped", "key": other_key}
    with pytest.raises(AssertionError, match="wrong key"):
        await driver.drop(key)
    toolkit.drop_stored.return_value = {"status": "stored", "key": key}
    with pytest.raises(AssertionError, match="invalid status"):
        await driver.drop(key)

    toolkit.get_result.return_value = {"raw_data": value}
    assert await driver.get(key) == value
    toolkit.get_result.assert_awaited_once_with(key=key, include_raw=True)
    toolkit.get_result.return_value = {}
    with pytest.raises(KeyError, match="raw_data"):
        await driver.get(key)

    for available in ([], [other_key], [other_key, "wm_run_13_c"]):
        toolkit.get_result.side_effect = KeyError(f"'{key}' not found. Available: {available}")
        assert await driver.get(key) is wm.MISSING

    for error in (
        KeyError(f"'{other_key}' not found. Available: []"),
        KeyError("catalog unavailable"),
        KeyError(f"'{key}' not found. Available: [invalid]"),
        KeyError(f"'{key}' not found. Available: []", "extra argument"),
    ):
        toolkit.get_result.side_effect = error
        with pytest.raises(KeyError) as raised:
            await driver.get(key)
        assert raised.value is error

    toolkit.list_stored.return_value = {"entries": [{"key": key}, {"key": other_key}]}
    assert await driver.keys() == {key, other_key}
    toolkit.list_stored.assert_awaited_once_with()
    for malformed in ({}, {"entries": "invalid"}, {"entries": [{}]}, {"entries": [{"key": 5}]}):
        toolkit.list_stored.return_value = malformed
        with pytest.raises(AssertionError, match="entries|listing entry"):
            await driver.keys()
