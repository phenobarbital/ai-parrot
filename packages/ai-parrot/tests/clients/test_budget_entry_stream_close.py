"""aclose() on a budget_entry-wrapped async generator closes the inner generator deterministically."""
from types import SimpleNamespace

import pytest

from parrot.clients.budget_scope import budget_entry


def _wrapped(state: dict):
    async def ask_stream(self, prompt: str = "", **kwargs):
        try:
            yield "a"
            yield "b"
        finally:
            state["closed"] = True

    return budget_entry(ask_stream, method_name="ask_stream")


@pytest.mark.parametrize("defaults_active", [False, True], ids=["no-budget-fast-path", "inactive-request"])
async def test_aclose_after_first_item_closes_inner(defaults_active):
    state: dict = {}
    wrapper = _wrapped(state)
    owner = SimpleNamespace(_budget_defaults_active=defaults_active)
    gen = wrapper(owner, "q")
    assert await anext(gen) == "a"
    await gen.aclose()
    assert state.get("closed") is True
