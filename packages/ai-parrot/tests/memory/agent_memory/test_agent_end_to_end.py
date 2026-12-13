"""Offline end-to-end proof: a real BasicAgent.ask reaches durable memory and a fresh agent recalls it.

Nothing here replaces the memory hooks: ``prepare_memory``/``complete_memory``, the exposure commit,
tool-attempt capture and its post-response flush, and the SQLite store are the production ones. Only the
LLM is an offline double, and it records exactly what the agent sends it.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator

import pytest

from parrot.bots.agent import BasicAgent
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage, CompletionUsage
from parrot.tools import tool

AGENT_NAME = "memory-e2e-agent"
TOOL_NAME = "check_inventory"
PREFERENCE = "respuestas cortas"
UNRELATED_QUESTION = "¿Cuál es la capital de Australia?"


class _RecordingClient(AbstractClient):
    """Offline client that records every prompt and can run one registered tool."""

    client_type = "memory-e2e"
    supported_models = ["stub"]

    def __init__(self, tool_to_run: str | None = None) -> None:
        """Initialize the recorded-call list and the optional tool to run.

        Args:
            tool_to_run: Name of a registered tool that ``ask`` executes once before answering.
        """
        super().__init__(model="stub")
        self.tool_to_run = tool_to_run
        self.calls: list[dict[str, Any]] = []

    async def get_client(self) -> "_RecordingClient":
        """Return the configured client."""
        return self

    async def _ensure_client(self) -> "_RecordingClient":
        """Satisfy the abstract client lifecycle."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        """Record the call, run the configured tool once through the real tool path, and answer."""
        self.calls.append({"prompt": prompt, **kwargs})
        if self.tool_to_run is not None:
            try:
                await self._execute_tool(self.tool_to_run, {})
            except Exception:  # noqa: BLE001 - the tool fails by design; the answer must still complete
                pass
        return AIMessage(
            input=prompt,
            output="reply",
            response="reply",
            model="stub",
            provider=self.client_type,
            usage=CompletionUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
        """Yield one deterministic response."""
        yield await self.ask(prompt, **kwargs)

    async def invoke(self, *args: Any, **kwargs: Any) -> AIMessage:
        """Satisfy the abstract client contract."""
        raise NotImplementedError

    async def resume(self, *args: Any, **kwargs: Any) -> AIMessage:
        """Satisfy the abstract client contract."""
        raise NotImplementedError

    @property
    def last_system_prompt(self) -> str:
        """Return the system prompt of the most recent call."""
        return str(self.calls[-1].get("system_prompt") or "")


class _FakeExtractionClient:
    """Return one explicit, verbatim preference without network access."""

    model = "fixture"

    async def ask(self, prompt: str, **kwargs: Any) -> SimpleNamespace:
        """Return the fixed preference as the extraction JSON."""
        return SimpleNamespace(
            output=json.dumps(
                [
                    {
                        "kind": "preference",
                        "normalized_key": "response_length",
                        "value": PREFERENCE,
                        "provenance": "explicit",
                    }
                ]
            )
        )


@tool
async def check_inventory() -> str:
    """Check the inventory service (always offline in this test)."""
    raise RuntimeError("inventory offline")


def _episodic_agent(client: _RecordingClient, storage: Path) -> BasicAgent:
    """Build one unconfigured agent with episodic memory and one failing tool over a shared SQLite file."""
    return BasicAgent(
        name=AGENT_NAME,
        llm=client,
        memory_type="memory",
        injection_detection=False,
        use_tools=True,
        tools=[check_inventory],
        enable_episodic_memory=True,
        agent_memory_config={"storage_path": str(storage), "max_episodic_warnings": 3},
    )


def _user_agent(client: _RecordingClient, storage: Path) -> BasicAgent:
    """Build one unconfigured agent with user memory and an offline extraction client."""
    agent = BasicAgent(
        name=AGENT_NAME,
        llm=client,
        memory_type="memory",
        injection_detection=False,
        enable_user_memory=True,
        agent_memory_config={"storage_path": str(storage)},
    )
    agent.memory_extraction_client_factory = _FakeExtractionClient
    return agent


async def _ask(agent: BasicAgent, question: str, *, user_id: str, session_id: str) -> None:
    """Run one public ask turn without vector context."""
    await agent.ask(question, user_id=user_id, session_id=session_id, use_vector_context=False)


@pytest.mark.asyncio
async def test_episodic_tool_failure_reaches_fresh_agent(tmp_path: Path) -> None:
    """A tool failure in session A is stored and warned about in a fresh agent's session B."""
    storage = tmp_path / "memory.sqlite3"

    first = _episodic_agent(_RecordingClient(tool_to_run=TOOL_NAME), storage)
    await first.configure()
    try:
        await _ask(first, "Check the inventory for blue widgets", user_id="alice", session_id="session-a")
        manager = first._memory_manager
        assert manager is not None and manager.episodic is not None
        rows = await manager.episodic._backend.get_recent({"agent_id": AGENT_NAME}, limit=20)
        tool_rows = [row for row in rows if row.category == "tool_execution"]
        assert len(tool_rows) == 1
        failure = tool_rows[0]
        assert failure.outcome == "failure"
        assert TOOL_NAME in failure.situation
        assert (failure.user_id, failure.session_id) == ("alice", "session-a")

        memory_tools = first._memory_tool_names
        assert memory_tools
        await first.configure()  # reconfiguring with the same config keeps one manager and one tool set
        assert first._memory_manager is manager
        assert first._memory_tool_names == memory_tools
        registered = first.tool_manager.list_tools()
        assert all(registered.count(name) == 1 for name in memory_tools)
    finally:
        await first.cleanup()

    client = _RecordingClient()
    second = _episodic_agent(client, storage)
    await second.configure()
    try:
        manager = second._memory_manager
        assert manager is not None
        committed: list[Any] = []
        commit = manager.commit_memory_exposure

        def recording_commit(context: Any, *, scope: Any) -> Any:
            """Observe the production exposure commit without changing it."""
            result = commit(context, scope=scope)
            committed.append(result)
            return result

        manager.commit_memory_exposure = recording_commit  # type: ignore[method-assign]
        # Recall scores the share of query terms an episode matches, so a short question naming the tool
        # deterministically reaches the stored failure (a long one dilutes the score below the threshold).
        await _ask(second, "Retry check_inventory", user_id="alice", session_id="session-b")

        assert TOOL_NAME in client.last_system_prompt
        assert len(committed) == 1 and committed[0].exposure_id
        assert failure.episode_id in {ref.memory_id for ref in committed[0].memory_refs}
        assert manager._memory_exposures == {}
        assert manager._active_memory_exposures == set()
    finally:
        await second.cleanup()


@pytest.mark.asyncio
async def test_user_fact_reaches_fresh_agent_session(tmp_path: Path) -> None:
    """An explicit preference from session A reaches a fresh agent in session B, never another user."""
    storage = tmp_path / "memory.sqlite3"

    first = _user_agent(_RecordingClient(), storage)
    await first.configure()
    try:
        await _ask(first, "Me gustan las respuestas cortas.", user_id="alice", session_id="session-a")
    finally:
        await first.cleanup()  # drains the owned background extraction before anything is asserted

    alice_client = _RecordingClient()
    alice = _user_agent(alice_client, storage)
    await alice.configure()
    try:
        await _ask(alice, UNRELATED_QUESTION, user_id="alice", session_id="session-b")
    finally:
        await alice.cleanup()
    assert PREFERENCE not in alice_client.calls[-1]["prompt"]
    assert PREFERENCE in alice_client.last_system_prompt

    bob_client = _RecordingClient()
    bob = _user_agent(bob_client, storage)
    await bob.configure()
    try:
        await _ask(bob, UNRELATED_QUESTION, user_id="bob", session_id="session-c")
    finally:
        await bob.cleanup()
    assert PREFERENCE not in bob_client.last_system_prompt
