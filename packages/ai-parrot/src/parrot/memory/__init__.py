"""Conversation memory package.

Every export resolves lazily (PEP 562). Importing any submodule (``parrot.memory.dynamics.models``, say) runs this
package first. An eager import here loaded the whole storage stack and the navconfig bootstrap into every consumer,
including the import-light ``parrot sdd`` helpers in a repository without ``env/`` (issue:f82571ff889e).
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .abstract import (
        ConversationHistory,
        ConversationMemory,
        ConversationTurn,
    )
    from .agent import (
        AgentMemory,
        AnswerMemory,
    )
    from .agent_memory import (
        AgentMemoryMixin,
    )
    from .compaction import (
        CompactionCommit,
        CompactionResult,
        ContextBudget,
        Limit,
        OmissionStore,
        TokenCount,
        TokenCounter,
        ToolInvocation,
        ToolStatus,
        TurnState,
        TurnView,
        compact_history,
    )
    from .episodic import (
        EpisodicMemoryStore,
        EpisodicMemoryToolkit,
    )
    from .file import (
        FileConversationMemory,
    )
    from .persistence import (
        CONVERSATION_DELETED_TOPIC,
        TURN_COMPLETED_TOPIC,
        BusTurnPublisher,
        TurnPresentation,
        TurnPublisher,
        turn_event_id,
    )
    from .mem import (
        InMemoryConversation,
    )
    from .redis import (
        RedisConversation,
    )
    from .hydration import (
        HydrationError,
        HydrationNotReadyError,
        HydrationSource,
        HydrationUnavailableError,
        LocalSequenceAllocator,
        RedisSequenceAllocator,
        SequenceAllocator,
        SessionDeletedError,
    )
    from .render import (
        HistoryMessage,
        render_history,
    )
    from .parts import (
        MessagePart,
        render_parts_text,
    )
    from .unified import (
        ContextAssembler,
        MemoryConfig,
        MemoryContext,
        UnifiedMemoryManager,
    )
    from .dream import (
        BrainStore,
        DistilledKnowledge,
        DreamConfig,
        DreamCycleReport,
        DreamCycleRunner,
        DreamScheduler,
        DreamState,
        load_state,
        save_state,
    )

# Every other export (issue:f82571ff889e): resolved on first access, so importing a submodule such as
# ``parrot.memory.dynamics.models`` does not load the storage backends or bootstrap navconfig.
_LAZY_EXPORTS: dict[str, str] = {
    "ConversationHistory": "parrot.memory.abstract",
    "ConversationMemory": "parrot.memory.abstract",
    "ConversationTurn": "parrot.memory.abstract",
    "AgentMemory": "parrot.memory.agent",
    "AnswerMemory": "parrot.memory.agent",
    "AgentMemoryMixin": "parrot.memory.agent_memory",
    "CompactionCommit": "parrot.memory.compaction",
    "CompactionResult": "parrot.memory.compaction",
    "ContextBudget": "parrot.memory.compaction",
    "Limit": "parrot.memory.compaction",
    "OmissionStore": "parrot.memory.compaction",
    "TokenCount": "parrot.memory.compaction",
    "TokenCounter": "parrot.memory.compaction",
    "ToolInvocation": "parrot.memory.compaction",
    "ToolStatus": "parrot.memory.compaction",
    "TurnState": "parrot.memory.compaction",
    "TurnView": "parrot.memory.compaction",
    "compact_history": "parrot.memory.compaction",
    "EpisodicMemoryStore": "parrot.memory.episodic",
    "EpisodicMemoryToolkit": "parrot.memory.episodic",
    "FileConversationMemory": "parrot.memory.file",
    "CONVERSATION_DELETED_TOPIC": "parrot.memory.persistence",
    "TURN_COMPLETED_TOPIC": "parrot.memory.persistence",
    "BusTurnPublisher": "parrot.memory.persistence",
    "TurnPresentation": "parrot.memory.persistence",
    "TurnPublisher": "parrot.memory.persistence",
    "turn_event_id": "parrot.memory.persistence",
    "InMemoryConversation": "parrot.memory.mem",
    "RedisConversation": "parrot.memory.redis",
    "HydrationError": "parrot.memory.hydration",
    "HydrationNotReadyError": "parrot.memory.hydration",
    "HydrationSource": "parrot.memory.hydration",
    "HydrationUnavailableError": "parrot.memory.hydration",
    "LocalSequenceAllocator": "parrot.memory.hydration",
    "RedisSequenceAllocator": "parrot.memory.hydration",
    "SequenceAllocator": "parrot.memory.hydration",
    "SessionDeletedError": "parrot.memory.hydration",
    "HistoryMessage": "parrot.memory.render",
    "render_history": "parrot.memory.render",
    "MessagePart": "parrot.memory.parts",
    "render_parts_text": "parrot.memory.parts",
    "ContextAssembler": "parrot.memory.unified",
    "MemoryConfig": "parrot.memory.unified",
    "MemoryContext": "parrot.memory.unified",
    "UnifiedMemoryManager": "parrot.memory.unified",
}

# Dream-cycle (FEAT-390) re-exports are resolved lazily (PEP 562) so that
# `import parrot.memory` does NOT unconditionally pull in the wiki
# retrieval plane / aiosqlite for every consumer — only agents that
# actually touch the brain (`enable_brain=True`) trigger this import.
# Post-review fix: this block used to be a plain eager `from .dream import
# (...)`, which broke the "enable_brain=False is byte-identical to today"
# requirement at import time, not just at runtime.
_DREAM_EXPORTS: dict[str, str] = dict.fromkeys(
    (
        "BrainStore",
        "DistilledKnowledge",
        "DreamConfig",
        "DreamCycleReport",
        "DreamCycleRunner",
        "DreamScheduler",
        "DreamState",
        "load_state",
        "save_state",
    ),
    "parrot.memory.dream",
)


def __getattr__(name: str):
    """Resolve a package export (dream-cycle ones included) on first access and cache it."""
    module_path = _LAZY_EXPORTS.get(name) or _DREAM_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    import importlib

    module = importlib.import_module(module_path)
    value = getattr(module, name)
    globals()[name] = value  # cache for subsequent lookups
    return value


def __dir__() -> list[str]:
    """Expose the lazy exports to :func:`dir`."""
    return sorted(set(globals()) | set(_LAZY_EXPORTS) | set(_DREAM_EXPORTS))


__all__ = [
    "AgentMemory",
    "AgentMemoryMixin",
    "AnswerMemory",
    "BusTurnPublisher",
    "BrainStore",
    "CompactionCommit",
    "CompactionResult",
    "ContextAssembler",
    "ContextBudget",
    "ConversationHistory",
    "ConversationMemory",
    "ConversationTurn",
    "CONVERSATION_DELETED_TOPIC",
    "DistilledKnowledge",
    "DreamConfig",
    "DreamCycleReport",
    "DreamCycleRunner",
    "DreamScheduler",
    "DreamState",
    "EpisodicMemoryStore",
    "EpisodicMemoryToolkit",
    "FileConversationMemory",
    "HistoryMessage",
    "HydrationError",
    "HydrationNotReadyError",
    "HydrationSource",
    "HydrationUnavailableError",
    "LocalSequenceAllocator",
    "RedisSequenceAllocator",
    "SequenceAllocator",
    "SessionDeletedError",
    "InMemoryConversation",
    "Limit",
    "MemoryConfig",
    "MemoryContext",
    "MessagePart",
    "OmissionStore",
    "RedisConversation",
    "TokenCount",
    "TokenCounter",
    "TURN_COMPLETED_TOPIC",
    "ToolInvocation",
    "ToolStatus",
    "TurnPresentation",
    "TurnPublisher",
    "TurnState",
    "TurnView",
    "UnifiedMemoryManager",
    "compact_history",
    "render_history",
    "render_parts_text",
    "turn_event_id",
    "load_state",
    "save_state",
]
