"""Run the shared model against real and faulty in-process memory."""

from __future__ import annotations

from itertools import count
from types import ModuleType

import pytest
from hypothesis.stateful import run_state_machine_as_test

from parrot.tools.working_memory.tool import WorkingMemoryToolkit


def test_working_memory_machine_in_process(stateful_support: ModuleType, stateful_working_memory: ModuleType) -> None:
    """Use a fresh toolkit per generated example."""
    wm = stateful_working_memory
    with stateful_support.own_loop_runner() as run:
        machine = wm.make_working_memory_machine(
            lambda: wm.InProcessDriver(WorkingMemoryToolkit()), run, (f"wm_run_{i}_" for i in count())
        )
        run_state_machine_as_test(machine, settings=stateful_support.machine_settings())


def test_working_memory_machine_detects_seeded_bug(
    stateful_support: ModuleType, stateful_working_memory: ModuleType
) -> None:
    """Prove that a false successful drop violates the listing invariant."""

    class FaultyDropToolkit(WorkingMemoryToolkit):
        """Report successful drops while retaining stored values."""

        async def drop_stored(self, key: str) -> dict[str, str]:
            """Return the expected response without removing the key."""
            return {"status": "dropped", "key": key}

    wm = stateful_working_memory
    with stateful_support.own_loop_runner() as run:
        machine = wm.make_working_memory_machine(
            lambda: wm.InProcessDriver(FaultyDropToolkit()), run, (f"wm_fault_{i}_" for i in count())
        )()
        machine.store("a", {"v": 1})
        machine.check_listing()
        machine.drop("a")
        with pytest.raises(AssertionError, match="^Working-memory listing mismatch:") as raised:
            try:
                machine.check_listing()
            finally:
                machine.teardown()
        assert any("still contains" in note for note in raised.value.__notes__)
