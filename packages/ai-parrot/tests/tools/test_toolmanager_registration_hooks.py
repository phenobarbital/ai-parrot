"""Registration bindings survive cloning without sharing mutable hook collections."""

from typing import Any

from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolManager


class ProbeTool(AbstractTool):
    """Minimal tool to exercise registration without provider dependencies."""

    async def _execute(self, **kwargs: Any) -> str:
        return "ok"


def test_registration_hooks_cover_existing_added_and_registered_tools() -> None:
    """One hook applies to existing tools, register_tool and add_tool, without duplicate future calls."""
    manager = ToolManager(include_search_tool=False)
    existing = ProbeTool(name="existing")
    manager.add_tool(existing)
    seen: list[AbstractTool] = []
    manager.add_registration_hook(seen.append)
    assert seen == [existing]
    manager.add_registration_hook(seen.append)
    seen.clear()
    first, second = ProbeTool(name="first"), ProbeTool(name="second")
    manager.register_tool(first)
    manager.add_tool(second)
    assert seen == [first, second]


def test_cloned_registration_hooks_are_independently_extensible() -> None:
    """A session clone inherits the agent binder but cannot add hooks to sibling managers."""
    manager = ToolManager(include_search_tool=False)
    shared: list[AbstractTool] = []
    only_clone: list[AbstractTool] = []
    manager.add_registration_hook(shared.append)
    clone = manager.clone()
    clone.add_registration_hook(only_clone.append)
    a, b = ProbeTool(name="a"), ProbeTool(name="b")
    clone.register_tool(a)
    manager.register_tool(b)
    assert shared == [a, b]
    assert only_clone == [a]
    assert manager.list_tools() == ["b"]
