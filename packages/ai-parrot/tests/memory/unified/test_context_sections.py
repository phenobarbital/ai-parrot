"""Fixed-cap user sections in the context assembler (FEAT-942 M5)."""

from __future__ import annotations

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.unified.context import ContextAssembler
from parrot.memory.unified.models import MemoryCandidate, MemoryConfig


def _scope(*, user_id: str | None = "user-1") -> MemoryRequestScope:
    """Build a deterministic runtime scope for fixed-section tests."""
    return MemoryRequestScope(
        tenant_id="tenant-1",
        agent_id="agent-1",
        user_id=user_id,
        turn_id="turn-1",
        identity_provenance="runtime_derived",
    )


def _candidate(
    scope: MemoryRequestScope,
    *,
    memory_id: str,
    text: str,
    source: str,
    candidate_type: str,
    relevance: float = 1.0,
) -> MemoryCandidate:
    """Build a typed candidate with deterministic identity metadata."""
    return MemoryCandidate(
        scope=scope,
        memory_id=memory_id,
        content_version="1",
        source=source,
        text=text,
        relevance=relevance,
        candidate_type=candidate_type,
    )


def _intention(text: str, relevance: float, *, scope: MemoryRequestScope | None = None) -> MemoryCandidate:
    """Build an intention candidate for one request scope."""
    return _candidate(
        scope or _scope(),
        memory_id="intention-1",
        text=text,
        source="user_intention",
        candidate_type="user",
        relevance=relevance,
    )


def test_due_intention_is_delivered_without_query_overlap() -> None:
    """A fixed section delivers an in-scope due intention regardless of lexical ranking (AC6, AC12)."""
    scope = _scope()
    foreign_scope = _scope(user_id="other-user")
    context = ContextAssembler(MemoryConfig(enable_intentions=True)).assemble_candidates(
        [
            _intention("[due] renew passport", 0.2, scope=scope),
            _intention("[due] foreign secret", 1.0, scope=foreign_scope),
        ],
        scope=scope,
    )

    assert context.pending_intentions == "[due] renew passport"
    assert "foreign secret" not in context.pending_intentions
    assert context.delivered_refs == ("user_intention:intention-1:1",)
    assert "<pending_intentions>\n[due] renew passport\n</pending_intentions>" in context.to_prompt_string()


@pytest.mark.parametrize("priority", ["high", "normal"])
def test_fixed_sections_respect_total_budget(priority: str) -> None:
    """Fixed sections and every weighted section remain within the configured total budget (AC11)."""
    scope = _scope()
    config = MemoryConfig(
        max_context_tokens=100,
        enable_user_memory=True,
        enable_brain=True,
        enable_intentions=True,
        enable_user_schemas=True,
        intention_context_tokens=20,
        schema_context_tokens=20,
        user_context_tokens=20,
        user_priority=priority,
    )
    candidates = [
        _intention("I" * 80, 1.0, scope=scope),
        _candidate(
            scope,
            memory_id="schema-1",
            text="S" * 80,
            source="user_schema",
            candidate_type="user",
        ),
        _candidate(scope, memory_id="episode-1", text="E" * 40, source="episodic", candidate_type="episodic"),
        _candidate(scope, memory_id="skill-1", text="K" * 40, source="skill", candidate_type="skill"),
        _candidate(scope, memory_id="brain-1", text="B" * 40, source="brain", candidate_type="brain"),
        _candidate(scope, memory_id="user-1", text="U" * 40, source="user_memory", candidate_type="user"),
    ]

    context = ContextAssembler(config).assemble_candidates(candidates, scope=scope)

    assert context.tokens_used <= config.max_context_tokens
    assert context.pending_intentions == "I" * 80
    assert context.user_schemas == "S" * 80
    assert context.episodic_warnings == "E" * 40
    assert context.relevant_skills == "K" * 40
    assert context.semantic_knowledge == "B" * 40
    assert context.user_knowledge == "U" * 40
    assert context.delivered_refs[:2] == ("user_intention:intention-1:1", "user_schema:schema-1:1")


def test_default_config_output_is_unchanged() -> None:
    """Disabled fixed-section flags leave legacy assembly byte-identical (AC10)."""
    scope = _scope()
    assembler = ContextAssembler(MemoryConfig())
    legacy = _candidate(
        scope,
        memory_id="episode-1",
        text="Use an unrelated authenticated endpoint.",
        source="episodic",
        candidate_type="episodic",
    )
    ignored_intention = _intention("[due] renew passport", 1.0, scope=scope)
    ignored_schema = _candidate(
        scope,
        memory_id="schema-1",
        text="The user prefers concise updates.",
        source="user_schema",
        candidate_type="user",
    )

    expected = assembler.assemble_candidates([legacy], scope=scope)
    actual = assembler.assemble_candidates([legacy, ignored_intention, ignored_schema], scope=scope)

    assert actual.model_dump() == expected.model_dump()


@pytest.mark.parametrize("source", ["user_intention", "user_schema"])
def test_user_derived_candidates_reject_dynamics_state(source: str) -> None:
    """User-derived candidates cannot carry experiential dynamics state (AC32)."""
    with pytest.raises(ValueError, match="user candidates cannot carry an experiential dynamics state"):
        MemoryCandidate(
            scope=_scope(),
            memory_id="derived-1",
            content_version="1",
            text="derived data",
            source=source,
            candidate_type="user",
            relevance=1.0,
            dynamics_state_ref="state-1",
        )
