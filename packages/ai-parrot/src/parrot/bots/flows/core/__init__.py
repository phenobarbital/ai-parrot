"""parrot.bots.flows.core — canonical public API for flow primitives.

All shared types, FSM, node hierarchy, result models, context, transitions,
and storage mixins are available from this single import path.

Usage::

    from parrot.bots.flows.core import (
        AgentLike, FlowStatus,
        AgentTaskMachine, TransitionCondition,
        Node, AgentNode, StartNode, EndNode,
        FlowResult, NodeExecutionInfo, FlowContext, FlowTransition,
        ExecutionMemory, PersistenceMixin, SynthesisMixin,
    )

Every export resolves lazily on first access (PEP 562): importing a submodule such as
``parrot.bots.flows.core.gates`` runs this package first, and the eager FSM/storage imports loaded the
navconfig bootstrap into import-light consumers such as the ``parrot sdd`` helpers (issue:f82571ff889e).
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .types import (
        AgentLike,
        AgentRef,
        DependencyResults,
        PromptBuilder,
        ActionCallback,
        CrewHookCallback,
        FlowStatus,
    )
    from .fsm import (
        AgentTaskMachine,
        TransitionCondition,
    )
    from .node import (
        Node,
        AgentNode,
        StartNode,
        EndNode,
    )
    from .result import (
        FlowResult,
        NodeExecutionInfo,
        NodeResult,
        build_node_metadata,
        determine_run_status,
    )
    from .context import (
        FlowContext,
    )
    from .transition import (
        FlowTransition,
    )
    from .storage import (
        ExecutionMemory,
        PersistenceMixin,
        SynthesisMixin,
        VectorStoreMixin,
    )

_LAZY_EXPORTS: dict[str, str] = {
    "AgentLike": ".types",
    "AgentRef": ".types",
    "DependencyResults": ".types",
    "PromptBuilder": ".types",
    "ActionCallback": ".types",
    "CrewHookCallback": ".types",
    "FlowStatus": ".types",
    "AgentTaskMachine": ".fsm",
    "TransitionCondition": ".fsm",
    "Node": ".node",
    "AgentNode": ".node",
    "StartNode": ".node",
    "EndNode": ".node",
    "FlowResult": ".result",
    "NodeExecutionInfo": ".result",
    "NodeResult": ".result",
    "build_node_metadata": ".result",
    "determine_run_status": ".result",
    "FlowContext": ".context",
    "FlowTransition": ".transition",
    "ExecutionMemory": ".storage",
    "PersistenceMixin": ".storage",
    "SynthesisMixin": ".storage",
    "VectorStoreMixin": ".storage",
}


def __getattr__(name: str) -> Any:
    """Resolve a package export on first access and cache it (PEP 562).

    Args:
        name: Attribute being looked up on the package.

    Returns:
        The resolved attribute.

    Raises:
        AttributeError: If ``name`` is not an export of this package.
    """
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Expose the lazy exports to :func:`dir`."""
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


__all__ = [
    # Types & protocols
    "AgentLike",
    "AgentRef",
    "DependencyResults",
    "PromptBuilder",
    "ActionCallback",
    "CrewHookCallback",
    "FlowStatus",
    # FSM
    "AgentTaskMachine",
    "TransitionCondition",
    # Node hierarchy
    "Node",
    "AgentNode",
    "StartNode",
    "EndNode",
    # Result models
    "FlowResult",
    "NodeExecutionInfo",
    "NodeResult",
    "build_node_metadata",
    "determine_run_status",
    # Context
    "FlowContext",
    # Transitions
    "FlowTransition",
    # Storage
    "ExecutionMemory",
    "VectorStoreMixin",
    "PersistenceMixin",
    "SynthesisMixin",
]
