"""ToolManager lifecycle properties."""

from __future__ import annotations
from types import ModuleType
from typing import Final
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.tools.manager import ToolManager, ToolDefinition

TOOL_NAMES: Final = ("a", "b", "c", "d")
SYNC_ONLY_NAME: Final = "z"
SCHEMA: Final = {"type": "object"}


def _noop(**_: object) -> None:
    """Stand in for a tool body; these rules never execute a tool."""


def _definition(name: str) -> ToolDefinition:
    """Build a complete definition without executing anything."""
    return ToolDefinition(name=name, description=f"Tool {name}", input_schema=dict(SCHEMA), function=_noop)


def make_toolmanager_machine() -> type[RuleBasedStateMachine]:
    """Build the lifecycle machine."""

    class Machine(RuleBasedStateMachine):
        """Compare public observations with an identity map."""

        def __init__(self) -> None:
            """Snapshot the fresh manager."""
            super().__init__()
            self.tm = ToolManager()
            self.model: dict[str, object] = {n: self.tm.get_tool(n) for n in self.tm.list_tools()}

        @rule(name=st.sampled_from(TOOL_NAMES))
        def register(self, name: str) -> None:
            """Register a complete definition by parts."""
            present = name in self.model
            self.tm.register(name=name, description=f"Tool {name}", input_schema=dict(SCHEMA), function=_noop)
            if present:
                # Duplicate registration keeps the original object.
                assert self.tm.get_tool(name) is self.model[name]
            else:
                tool = self.tm.get_tool(name)
                assert tool is not None
                self.model[name] = tool

        @rule(name=st.sampled_from(TOOL_NAMES))
        def add_tool(self, name: str) -> None:
            """Upsert a fresh ToolDefinition."""
            tool = _definition(name)
            self.tm.add_tool(tool, name=name)
            assert self.tm.get_tool(name) is tool
            self.model[name] = tool

        @rule(name=st.sampled_from(TOOL_NAMES))
        def unregister_tool(self, name: str) -> None:
            """Check membership before deletion."""
            present = name in self.model
            assert self.tm.unregister_tool(name) is present
            self.model.pop(name, None)

        @rule(name=st.sampled_from(TOOL_NAMES))
        def remove_tool(self, name: str) -> None:
            """Remove even an absent name."""
            assert self.tm.remove_tool(name) is None
            self.model.pop(name, None)

        @rule()
        def clear_tools(self) -> None:
            """Clear both collections."""
            self.tm.clear_tools()
            self.model.clear()

        @rule(name=st.sampled_from(TOOL_NAMES))
        def sync(self, name: str) -> None:
            """Copy absent entries from a second manager."""
            peer = ToolManager()
            peer_tools = {n: _definition(n) for n in (SYNC_ONLY_NAME, name)}
            for tool in peer_tools.values():
                peer.add_tool(tool)
            self.tm.sync(peer)
            for n, tool in peer_tools.items():
                # Existing identities are retained; only absent names are copied.
                self.model.setdefault(n, tool)

        @invariant()
        def check_model(self) -> None:
            """Check size, names, identities and categories."""
            assert len(self.tm) == len(self.model)
            assert set(self.tm.list_tools()) == set(self.model)
            names = set(TOOL_NAMES) | {SYNC_ONLY_NAME} | set(self.model) | set(self.tm.list_tools())
            for n in names:
                assert self.tm.get_tool(n) is self.model.get(n)
            # Production category gap: no ToolManager lifecycle operation populates _categories.
            # The ledger issue ID is pending filing by the orchestrator; cite it here once assigned.
            assert self.tm.list_categories() == []

    return Machine


def test_toolmanager_machine(stateful_support: ModuleType) -> None:
    """Run the manager model with explicit settings."""
    run_state_machine_as_test(make_toolmanager_machine(), settings=stateful_support.machine_settings())
