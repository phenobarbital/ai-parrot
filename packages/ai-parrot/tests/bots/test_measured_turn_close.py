"""An early close must reach the wrapped stream when turn metrics are off."""

from types import SimpleNamespace
from typing import AsyncIterator

import pytest

from parrot.bots.abstract import measured_turn


@pytest.mark.asyncio
async def test_disabled_metrics_stream_closes_the_wrapped_generator() -> None:
    """``aclose()`` on the wrapper runs the inner generator's cleanup immediately."""
    closed: list[bool] = []

    @measured_turn(streaming=True)
    async def stream(self: SimpleNamespace) -> AsyncIterator[int]:
        try:
            yield 1
            yield 2
        finally:
            closed.append(True)

    wrapped = stream(SimpleNamespace(collect_turn_performance=False))
    assert await anext(wrapped) == 1
    await wrapped.aclose()
    assert closed == [True]
