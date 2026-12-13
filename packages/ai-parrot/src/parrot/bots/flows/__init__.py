"""parrot.bots.flows — shared orchestration primitives for AgentCrew & AgentsFlow.

All public symbols are re-exported from sub-packages:

- ``core``: shared types, FSM, nodes, result models, context, storage
- ``crew``: ``AgentCrew``, ``CrewAgentNode``
- ``agents``: orchestrator agents
- ``tools``: ``ResultRetrievalTool``
- ``flow``: ``AgentsFlow``, flow definition models, decision nodes

Usage::

    from parrot.bots.flows import (
        AgentLike, FlowStatus,
        Node, AgentNode, FlowResult, FlowContext, FlowTransition,
        AgentCrew, CrewAgentNode,
        OrchestratorAgent,
        ResultRetrievalTool,
        AgentsFlow,
        FlowDefinition, NodeDefinition, EdgeDefinition,
        DecisionFlowNode, BinaryDecision,
    )

Demoted (submodule-only — not exported at root):
- ``CELPredicateEvaluator``  → ``parrot.bots.flows.flow.cel_evaluator``
- ``ACTION_REGISTRY``, action classes → ``parrot.bots.flows.flow.actions``
- ``FlowLoader`` → ``parrot.bots.flows.flow.loader``
- ``from_svelteflow``, ``to_svelteflow`` → ``parrot.bots.flows.flow.svelteflow``

Every export resolves lazily on first access (PEP 562): importing a submodule such as
``parrot.bots.flows.core.gates`` runs this package first, and eager re-exports loaded the crew, agents and
flow stacks (and the navconfig bootstrap) into import-light consumers such as the ``parrot sdd`` helpers
(issue:f82571ff889e).
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .core import (
        AgentLike,
        AgentRef,
        DependencyResults,
        PromptBuilder,
        ActionCallback,
        CrewHookCallback,
        FlowStatus,
        AgentTaskMachine,
        TransitionCondition,
        Node,
        AgentNode,
        StartNode,
        EndNode,
        FlowResult,
        NodeExecutionInfo,
        NodeResult,
        FlowContext,
        FlowTransition,
        ExecutionMemory,
        VectorStoreMixin,
        PersistenceMixin,
        SynthesisMixin,
    )
    from .crew import (
        AgentCrew,
        CrewAgentNode,
    )
    from .agents import (
        OrchestratorAgent,
        A2AOrchestratorAgent,
    )
    from .tools import (
        ResultRetrievalTool,
    )
    from .flow import (
        AgentsFlow,
        NODE_REGISTRY,
        register_node,
        CompletionEvent,
        FlowEdge,
        EDGE_CONDITIONS,
        FlowLifecycleAdapter,
    )
    from .flow.definition import (
        FlowDefinition,
        NodeDefinition,
        EdgeDefinition,
    )
    from .flow import (
        DecisionFlowNode,
        InteractiveDecisionFlowNode,
        InteractiveDecisionNode,
        BinaryDecision,
        ApprovalDecision,
        MultiChoiceDecision,
    )

_LAZY_EXPORTS: dict[str, str] = {
    "AgentLike": ".core",
    "AgentRef": ".core",
    "DependencyResults": ".core",
    "PromptBuilder": ".core",
    "ActionCallback": ".core",
    "CrewHookCallback": ".core",
    "FlowStatus": ".core",
    "AgentTaskMachine": ".core",
    "TransitionCondition": ".core",
    "Node": ".core",
    "AgentNode": ".core",
    "StartNode": ".core",
    "EndNode": ".core",
    "FlowResult": ".core",
    "NodeExecutionInfo": ".core",
    "NodeResult": ".core",
    "FlowContext": ".core",
    "FlowTransition": ".core",
    "ExecutionMemory": ".core",
    "VectorStoreMixin": ".core",
    "PersistenceMixin": ".core",
    "SynthesisMixin": ".core",
    "AgentCrew": ".crew",
    "CrewAgentNode": ".crew",
    "OrchestratorAgent": ".agents",
    "A2AOrchestratorAgent": ".agents",
    "ResultRetrievalTool": ".tools",
    "AgentsFlow": ".flow",
    "NODE_REGISTRY": ".flow",
    "register_node": ".flow",
    "CompletionEvent": ".flow",
    "FlowEdge": ".flow",
    "EDGE_CONDITIONS": ".flow",
    "FlowLifecycleAdapter": ".flow",
    "FlowDefinition": ".flow.definition",
    "NodeDefinition": ".flow.definition",
    "EdgeDefinition": ".flow.definition",
    "DecisionFlowNode": ".flow",
    "InteractiveDecisionFlowNode": ".flow",
    "InteractiveDecisionNode": ".flow",
    "BinaryDecision": ".flow",
    "ApprovalDecision": ".flow",
    "MultiChoiceDecision": ".flow",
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
    "NodeResult",
    "NodeExecutionInfo",
    # Context
    "FlowContext",
    # Transitions
    "FlowTransition",
    # Storage
    "ExecutionMemory",
    "VectorStoreMixin",
    "PersistenceMixin",
    "SynthesisMixin",
    # Crew
    "AgentCrew",
    "CrewAgentNode",
    # Orchestrator agents
    "OrchestratorAgent",
    "A2AOrchestratorAgent",
    # Tools
    "ResultRetrievalTool",
    # AgentsFlow executor
    "AgentsFlow",
    "NODE_REGISTRY",
    "register_node",
    "CompletionEvent",
    "FlowEdge",
    "EDGE_CONDITIONS",
    "FlowLifecycleAdapter",
    # Flow definition
    "FlowDefinition",
    "NodeDefinition",
    "EdgeDefinition",
    # Decision nodes
    "DecisionFlowNode",
    "InteractiveDecisionFlowNode",
    "InteractiveDecisionNode",  # backward-compatible alias for InteractiveDecisionFlowNode
    "BinaryDecision",
    "ApprovalDecision",
    "MultiChoiceDecision",
]
