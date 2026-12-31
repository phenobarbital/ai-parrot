"""Transport-independent working-memory properties."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Coroutine, Iterator
from typing import Any, Final, Protocol, TypeVar

from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from parrot.tools.working_memory.tool import WorkingMemoryToolkit

T = TypeVar("T")
MISSING: Final = object()
KEYS: Final = ("a", "b", "c", "d")


class WorkingMemoryDriver(Protocol):
    """Expose normalized working-memory operations."""

    async def store(self, key: str, value: dict[str, int]) -> None:
        """Store or replace one key."""

    async def drop(self, key: str) -> bool:
        """Return whether the key was dropped."""

    async def get(self, key: str) -> object:
        """Return raw data or MISSING for verified absence."""

    async def keys(self) -> set[str]:
        """List every key across namespaces."""


class InProcessDriver:
    """Adapt one toolkit instance."""

    def __init__(self, toolkit: WorkingMemoryToolkit) -> None:
        """Keep the supplied instance."""
        self.toolkit = toolkit

    async def store(self, key: str, value: dict[str, int]) -> None:
        """Check storage status."""
        result = await self.toolkit.store_result(key=key, data=value)
        assert isinstance(result, dict) and result.get("status") == "stored", f"store_result({key!r}): {result!r}"

    async def drop(self, key: str) -> bool:
        """Check key and status."""
        result = await self.toolkit.drop_stored(key=key)
        assert isinstance(result, dict) and result.get("key") == key, f"drop_stored({key!r}) returned the wrong key"
        status = result.get("status")
        assert status in ("dropped", "not_found"), f"drop_stored({key!r}) returned invalid status {status!r}"
        return status == "dropped"

    async def get(self, key: str) -> object:
        """Normalize verified absence only."""
        try:
            result = await self.toolkit.get_result(key=key, include_raw=True)
        except KeyError as exc:
            available_key = r"'[A-Za-z0-9_]+'"
            diagnostic = rf"'{re.escape(key)}' not found\. Available: \[(?:{available_key}(?:, {available_key})*)?\]"
            if len(exc.args) == 1 and isinstance(exc.args[0], str) and re.fullmatch(diagnostic, exc.args[0]):
                return MISSING
            raise
        return result["raw_data"]

    async def keys(self) -> set[str]:
        """List unfiltered string keys."""
        result = await self.toolkit.list_stored()
        assert isinstance(result, dict), f"list_stored() returned {result!r}"
        entries = result.get("entries")
        assert isinstance(entries, list), f"list_stored() returned invalid entries {entries!r}"
        keys: set[str] = set()
        for entry in entries:
            assert isinstance(entry, dict) and isinstance(entry.get("key"), str), f"Invalid listing entry {entry!r}"
            keys.add(entry["key"])
        return keys


def make_working_memory_machine(
    driver_factory: Callable[[], WorkingMemoryDriver],
    run: Callable[[Coroutine[Any, Any, T]], T],
    namespaces: Iterator[str],
) -> type[RuleBasedStateMachine]:
    """Build the same model for either driver."""

    class Machine(RuleBasedStateMachine):
        """Track unprefixed keys for one isolated example."""

        def __init__(self) -> None:
            """Allocate an example prefix and driver."""
            super().__init__()
            self.ns = next(namespaces)
            self.driver = driver_factory()
            self.model: dict[str, dict[str, int]] = {}
            assert not self._namespace_keys(), f"Working-memory namespace {self.ns!r} was not initially empty"

        def _namespace_keys(self) -> set[str]:
            """Return unprefixed keys belonging to this example."""
            return {key[len(self.ns) :] for key in run(self.driver.keys()) if key.startswith(self.ns)}

        @rule(key=st.sampled_from(KEYS), value=st.fixed_dictionaries({"v": st.integers()}))
        def store(self, key: str, value: dict[str, int]) -> None:
            """Upsert one prefixed value."""
            run(self.driver.store(self.ns + key, value))
            self.model[key] = value

        @rule(key=st.sampled_from(KEYS))
        def drop(self, key: str) -> None:
            """Check membership before deletion."""
            dropped = run(self.driver.drop(self.ns + key))
            assert dropped is (key in self.model), f"Unexpected drop result for {key!r}: {dropped!r}"
            self.model.pop(key, None)

        @rule(key=st.sampled_from(KEYS))
        def get(self, key: str) -> None:
            """Compare raw data or sentinel."""
            actual = run(self.driver.get(self.ns + key))
            if key in self.model:
                assert actual == self.model[key], f"Working-memory value mismatch for {key!r}"
            else:
                assert actual is MISSING, f"Working-memory read returned a value for absent key {key!r}"

        @invariant()
        def check_listing(self) -> None:
            """Check this namespace only."""
            actual = self._namespace_keys()
            assert actual == self.model.keys(), f"Working-memory listing mismatch: {actual!r} != {set(self.model)!r}"

        def teardown(self) -> None:
            """Drop remaining model keys and check emptiness."""
            primary_error = sys.exc_info()[1]
            try:
                for key in self.model:
                    run(self.driver.drop(self.ns + key))
                remaining = self._namespace_keys()
                assert not remaining, f"Working-memory namespace {self.ns!r} still contains {remaining!r} after cleanup"
            except Exception as cleanup_error:
                if primary_error is None:
                    raise
                primary_error.add_note(f"Working-memory cleanup failed: {cleanup_error!r}")

    return Machine
