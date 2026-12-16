"""Re-exports for all concrete lifecycle event classes.

FEAT-176 — Lifecycle Events System.

Import any event class from this package for convenience:

    from parrot.core.events.lifecycle.events import BeforeInvokeEvent

SubscriberErrorEvent lives in meta.py (not here) because it is a
meta-level event emitted by the registry, not by domain code.
"""

from parrot.core.events.lifecycle.events.agent import (
    AgentInitializedEvent,
    AgentConfiguredEvent,
    ToolManagerReadyEvent,
    AgentStatusChangedEvent,
)
from parrot.core.events.lifecycle.events.invoke import (
    BeforeInvokeEvent,
    AfterInvokeEvent,
    InvokeFailedEvent,
    TurnPerformanceEvent,
)
from parrot.core.events.lifecycle.events.client import (
    BeforeClientCallEvent,
    AfterClientCallEvent,
    ClientCallFailedEvent,
    ClientStreamChunkEvent,
    # FEAT-181: Prompt Caching Lifecycle Events
    PromptCacheAppliedEvent,
    PromptCacheSkippedEvent,
    # FEAT-397: Per-Round Token Usage Observability
    ClientRoundEvent,
)
from parrot.core.events.lifecycle.events.tool import (
    BeforeToolCallEvent,
    AfterToolCallEvent,
    ToolCallFailedEvent,
)
from parrot.core.events.lifecycle.events.message import MessageAddedEvent
from parrot.core.events.lifecycle.events.memory import Stage2CompactionNeededEvent
from parrot.core.events.lifecycle.events.flow import (
    FlowStartedEvent,
    FlowCompletedEvent,
    NodeStartedEvent,
    NodeCompletedEvent,
    NodeFailedEvent,
    NodeSkippedEvent,
)
from parrot.core.events.lifecycle.events.capability import CapabilityCallEvent  # FEAT-746

__all__ = [
    # Agent domain
    "AgentInitializedEvent",
    "AgentConfiguredEvent",
    "ToolManagerReadyEvent",
    "AgentStatusChangedEvent",
    # Invocation domain
    "BeforeInvokeEvent",
    "AfterInvokeEvent",
    "InvokeFailedEvent",
    "TurnPerformanceEvent",
    # Client domain
    "BeforeClientCallEvent",
    "AfterClientCallEvent",
    "ClientCallFailedEvent",
    "ClientStreamChunkEvent",
    # FEAT-181: Prompt caching domain
    "PromptCacheAppliedEvent",
    "PromptCacheSkippedEvent",
    # FEAT-397: Per-round token usage observability
    "ClientRoundEvent",
    # Tool domain
    "BeforeToolCallEvent",
    "AfterToolCallEvent",
    "ToolCallFailedEvent",
    # Message domain
    "MessageAddedEvent",
    # Memory domain (FEAT-525)
    "Stage2CompactionNeededEvent",
    # Flow / node orchestration domain (FEAT-176 Phase 1.5)
    "FlowStartedEvent",
    "FlowCompletedEvent",
    "NodeStartedEvent",
    "NodeCompletedEvent",
    "NodeFailedEvent",
    "NodeSkippedEvent",
    # FEAT-746: capability-call domain
    "CapabilityCallEvent",
]
