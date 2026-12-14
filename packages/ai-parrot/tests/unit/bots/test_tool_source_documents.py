"""HOTFIX-tool-source-documents-1 — tool source_documents through the bot entry points."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.flows.agents.orchestrator import OrchestratorAgent
from parrot.bots.flows.core.result import NodeResult
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage
from parrot.models.basic import CompletionUsage
from parrot.models.responses import SourceDocument
from parrot.tools.abstract import ToolResult
from parrot.tools.sources import SOURCE_DOCUMENTS_KEY
from parrot.tools.toolkit import AbstractToolkit


def _source(name: str, **overrides) -> dict:
    entry = SourceDocument(source=f"/docs/{name}", filename=name, **overrides).to_dict()
    return entry


class _RetrievalToolkit(AbstractToolkit):
    """Toolkit whose read tool attaches source_documents metadata."""

    async def read_document(self, topic: str) -> dict:
        """Read a document about a topic.

        Args:
            topic: Topic to read about.

        Returns:
            The document payload.
        """
        return {"topic": topic, "body": "text"}

    async def _post_execute(self, tool_name, result, /, **kwargs):
        result = await super()._post_execute(tool_name, result, **kwargs)
        if tool_name == "read_document":
            return ToolResult(
                result=result,
                metadata={SOURCE_DOCUMENTS_KEY: [_source(f"{result['topic']}.pdf", page_number=7)]},
            )
        return result


class _ToolClient(AbstractClient):
    """Offline stub client that calls its tool through the real _execute_tool path."""

    client_type = "tool-stub"
    supported_models = ["stub"]

    def __init__(self, tool_name: str = "read_document", tool_args: Optional[dict] = None, **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self._tool_name = tool_name
        self._tool_args = tool_args or {"topic": "rag"}
        self.seen_result: Any = None

    async def get_client(self) -> "_ToolClient":
        return self

    async def _ensure_client(self) -> "_ToolClient":
        return self

    def _message(self, prompt: str) -> AIMessage:
        return AIMessage(
            input=prompt,
            output="reply",
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
            turn_id=str(uuid.uuid4()),
        )

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        if self._tool_name:
            self.seen_result = await self._execute_tool(self._tool_name, dict(self._tool_args))
        return self._message(prompt)

    async def ask_stream(self, prompt: str, **kwargs: Any):
        if self._tool_name:
            self.seen_result = await self._execute_tool(self._tool_name, dict(self._tool_args))
        yield "partial "
        yield self._message(prompt)

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]):
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any):
        raise NotImplementedError


async def _make_bot(**bot_kwargs) -> BaseBot:
    bot = BaseBot(
        name=f"tool-sources-{uuid.uuid4()}",
        llm=_ToolClient(),
        tools=[_RetrievalToolkit()],
        memory_type="memory",
        injection_detection=False,
        use_conversation_history=False,
        **bot_kwargs,
    )
    await bot.configure()
    return bot


async def _collect_stream(bot: BaseBot, question: str, **kwargs) -> AIMessage:
    final: Optional[AIMessage] = None
    async for item in bot.ask_stream(question, **kwargs):
        if isinstance(item, AIMessage):
            final = item
    assert final is not None
    return final


async def test_ask_returns_tool_sources() -> None:
    bot = await _make_bot()
    response = await bot.ask("q", use_vector_context=False, use_conversation_history=False)
    filenames = [d["filename"] if isinstance(d, dict) else d.filename for d in response.source_documents]
    assert "rag.pdf" in filenames
    assert "rag.pdf" in response.context_sources


async def test_ask_stream_returns_tool_sources() -> None:
    bot = await _make_bot()
    final = await _collect_stream(bot, "q", use_vector_context=False, use_conversation_history=False)
    filenames = [d["filename"] if isinstance(d, dict) else d.filename for d in final.source_documents]
    assert "rag.pdf" in filenames


async def test_conversation_returns_tool_sources() -> None:
    bot = await _make_bot()
    with pytest.warns(DeprecationWarning):
        response = await bot.conversation("q", use_vector_context=False, use_conversation_history=False)
    filenames = [d["filename"] if isinstance(d, dict) else d.filename for d in response.source_documents]
    assert "rag.pdf" in filenames


async def test_ask_stream_returns_vector_sources_equal_to_ask() -> None:
    """AC-2/AC-3: vector store first, a passage found by both appears once."""
    vector_docs = [_source("vector.pdf", page_number=1), _source("rag.pdf", page_number=7)]
    vector_meta = {
        "search_results_count": 2,
        "search_type": "similarity",
        "score_threshold": 0.5,
        "sources": ["vector.pdf", "rag.pdf"],
        "source_documents": vector_docs,
        "context_sources": ["vector.pdf", "rag.pdf"],
    }

    async def fake_build_vector_context(question, **kwargs):
        return "some context", dict(vector_meta)

    bot = await _make_bot()
    bot._build_vector_context = fake_build_vector_context

    ask_response = await bot.ask("q", use_conversation_history=False)
    ask_names = [d["filename"] if isinstance(d, dict) else d.filename for d in ask_response.source_documents]
    assert ask_names == ["vector.pdf", "rag.pdf"]  # vector first, tool duplicate merged out

    bot2 = await _make_bot()
    bot2._build_vector_context = fake_build_vector_context
    final = await _collect_stream(bot2, "q", use_conversation_history=False)
    stream_names = [d["filename"] if isinstance(d, dict) else d.filename for d in final.source_documents]
    assert stream_names == ask_names
    assert final.used_vector_context is True
    assert final.search_results_count == 2
    assert final.context_sources == ["vector.pdf", "rag.pdf"]


async def test_return_sources_false_adds_no_tool_sources() -> None:
    bot = await _make_bot()
    response = await bot.ask("q", use_vector_context=False, use_conversation_history=False, return_sources=False)
    assert list(response.source_documents or []) == []


async def test_model_sees_the_same_value_with_and_without_sources() -> None:
    """AC-7: the tool result the model gets is unchanged by the metadata."""
    bot = await _make_bot()
    await bot.ask("q", use_vector_context=False, use_conversation_history=False)
    assert bot._llm.seen_result == {"topic": "rag", "body": "text"}


def test_orchestrator_synthesis_merges_own_and_agent_sources() -> None:
    """AC-8: synthesis mode returns the orchestrator's own sources and its agents'."""
    orchestrator = OrchestratorAgent.__new__(OrchestratorAgent)
    orchestrator.logger = MagicMock()

    own = SourceDocument(source="/docs/own.pdf", filename="own.pdf")
    agent_doc = SourceDocument(source="/docs/agent.pdf", filename="agent.pdf")
    response = AIMessage(
        input="q",
        output="synthesis",
        model="stub",
        provider="stub",
        usage=CompletionUsage(),
        source_documents=[own],
    )
    agent_results = {
        "agent_a": NodeResult(
            node_id="agent_a",
            node_name="agent_a",
            task="task",
            result="text",
            ai_message=AIMessage(
                input="q",
                output="a",
                model="stub",
                provider="stub",
                usage=CompletionUsage(),
                source_documents=[agent_doc],
            ),
        )
    }
    result = orchestrator._build_synthesis_response(response, agent_results)
    sources = [d.source for d in result.source_documents]
    assert sources == ["/docs/own.pdf", "/docs/agent.pdf"]
