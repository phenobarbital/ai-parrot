"""Local settings and bridges for stateful test suites."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import os
import sys
import types
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, TypeVar

import pytest

if TYPE_CHECKING:
    import hypothesis

GATE_EXAMPLES: Final = 100
GATE_STEPS: Final = 30
NIGHTLY_EXAMPLES: Final = 500
NIGHTLY_STEPS: Final = 50
RUN_TIMEOUT_S: Final = 10.0
PROFILE_ENV: Final = "HYPOTHESIS_PROFILE"
T = TypeVar("T")
Runner = Callable[[Coroutine[Any, Any, T]], T]


def machine_settings(*, wire: bool = False) -> hypothesis.settings:
    """Return the settings every state machine passes to ``run_state_machine_as_test``.

    Gate settings apply unless ``HYPOTHESIS_PROFILE`` is exactly ``nightly``.
    Health-check suppression is always explicit, so the built-in CI profile
    cannot leak into it. No profile is registered or loaded.

    Args:
        wire: True for a machine that drives a server over the network; it
            additionally suppresses ``HealthCheck.too_slow``.

    Returns:
        A settings object with no example database and no deadline.
    """
    from hypothesis import HealthCheck, settings

    nightly = os.environ.get(PROFILE_ENV) == "nightly"
    return settings(
        derandomize=not nightly,
        database=None,
        deadline=None,
        max_examples=NIGHTLY_EXAMPLES if nightly else GATE_EXAMPLES,
        stateful_step_count=NIGHTLY_STEPS if nightly else GATE_STEPS,
        suppress_health_check=[HealthCheck.too_slow] if wire else (),
    )


@contextlib.contextmanager
def own_loop_runner(timeout: float = RUN_TIMEOUT_S) -> Iterator[Runner]:
    """Own and close a new loop for synchronous tests.

    Args:
        timeout: Seconds each operation may take.

    Yields:
        ``run(coro)``, which raises ``TimeoutError`` past ``timeout``.
    """
    loop = asyncio.new_event_loop()

    def run(coro: Coroutine[Any, Any, T]) -> T:
        """Wait for one bounded operation."""
        return loop.run_until_complete(asyncio.wait_for(coro, timeout))

    try:
        yield run
    finally:
        loop.close()


def thread_runner(loop: asyncio.AbstractEventLoop, timeout: float = RUN_TIMEOUT_S) -> Runner:
    """Bridge a worker to the pytest event loop.

    Never call the returned runner from ``loop`` itself: it blocks the caller.

    Args:
        loop: The running loop that executes the coroutines.
        timeout: Seconds each operation may take.

    Returns:
        ``run(coro)``, which raises ``TimeoutError`` past ``timeout`` and
        cancels the scheduled operation.
    """

    def run(coro: Coroutine[Any, Any, T]) -> T:
        """Schedule one bounded operation from another thread."""
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout)
        except TimeoutError:
            future.cancel()
            raise

    return run


@pytest.fixture(scope="session")
def stateful_support() -> types.ModuleType:
    """Return the shared support module."""
    return sys.modules["parrot_stateful_support"]


@pytest.fixture(scope="session")
def stateful_working_memory() -> types.ModuleType:
    """Load the adjacent machine module once on demand."""
    name = "parrot_stateful_working_memory"
    path = Path(__file__).resolve().with_name("stateful_working_memory.py")
    cached = sys.modules.get(name)
    if cached is not None:
        return cached

    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load the test helper {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module
