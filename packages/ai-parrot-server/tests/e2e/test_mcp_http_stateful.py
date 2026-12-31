"""Run the working-memory model over supervised loopback HTTP."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from itertools import count
from types import ModuleType
from typing import Any
from uuid import uuid4

import aiohttp
import pytest
from hypothesis.stateful import run_state_machine_as_test

from parrot.e2e.models import TargetConfig
from parrot.e2e.supervisor import AdapterResolver, E2ESupervisor
from parrot.e2e.targets.mcp import build_mcp_toolkit_adapter


async def _initialize(session: aiohttp.ClientSession, base_url: str) -> None:
    """Initialize the MCP child and require HTTP and JSON-RPC success.

    Args:
        session: Open asynchronous HTTP client session.
        base_url: Target loopback base URL.
    """
    async with session.post(
        f"{base_url}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    ) as response:
        assert response.status == 200, f"initialize: HTTP status {response.status}"
        envelope = await response.json()
    assert isinstance(envelope, dict), "initialize: expected a JSON-RPC object"
    assert envelope.get("jsonrpc") == "2.0", "initialize: expected JSON-RPC 2.0"
    assert envelope.get("id") == 1, f"initialize: response ID {envelope.get('id')!r} != 1"
    assert "error" not in envelope, f"initialize: JSON-RPC error {envelope.get('error')!r}"
    assert "result" in envelope, "initialize: missing result"


async def _check_no_leaks(driver: Any, prefix: str, primary: BaseException | None) -> None:
    """Fail if any key under the run prefix survives; never mask a primary error.

    Args:
        driver: The loop-owned working-memory driver used for the listing.
        prefix: Run prefix every generated key starts with.
        primary: The error already propagating from the run, if any.
    """
    try:
        leaked = sorted(key for key in await driver.keys() if key.startswith(prefix))
        assert not leaked, f"generated working-memory keys remain under {prefix!r}: {leaked!r}"
    except Exception as cleanup_error:
        if primary is None:
            raise
        primary.add_note(f"Working-memory leak check failed: {cleanup_error!r}")


@pytest.mark.e2e
async def test_working_memory_machine_over_http(
    e2e_supervisor_factory: Callable[[AdapterResolver | None], E2ESupervisor],
    mcp_toolkit_config: TargetConfig,
    stateful_support: ModuleType,
    stateful_working_memory: ModuleType,
) -> None:
    """Run all examples over one child, checking cleanup even after failures."""
    adapter = build_mcp_toolkit_adapter()
    supervisor = e2e_supervisor_factory(lambda _kind: adapter)
    state = await supervisor.start("mcp-http", mcp_toolkit_config)
    primary: BaseException | None = None
    try:
        assert state.status == "ready"
        endpoint = adapter._endpoints[state.run_id]
        base_url = f"http://{endpoint.host}:{endpoint.port}"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            await _initialize(session, base_url)
            wm = stateful_working_memory
            driver = wm.HttpDriver(session, base_url)
            prefix = f"wm_{uuid4().hex}_"
            run = stateful_support.thread_runner(asyncio.get_running_loop())
            machine = wm.make_working_memory_machine(lambda: driver, run, (f"{prefix}{i}_" for i in count()))
            try:
                await asyncio.to_thread(
                    run_state_machine_as_test, machine, settings=stateful_support.machine_settings(wire=True)
                )
            except BaseException as exc:
                primary = exc
                await _check_no_leaks(driver, prefix, primary)
                raise
            await _check_no_leaks(driver, prefix, None)
    except BaseException as exc:
        primary = exc
        raise
    finally:
        try:
            final = await supervisor.stop(state.run_id)
            assert final.status == "stopped" and final.cleanup_complete is True, f"target cleanup incomplete: {final!r}"
        except Exception as cleanup_error:
            if primary is None:
                raise
            primary.add_note(f"Target cleanup failed: {cleanup_error!r}")
