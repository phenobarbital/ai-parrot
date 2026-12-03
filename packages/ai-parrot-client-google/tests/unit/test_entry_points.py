"""TASK-2851: every `GoogleGenAIClient`/`GeminiLiveClient` provider_keys
entry must be discoverable as a real `parrot.clients` entry point,
resolving to the exact class.

FEAT-937 (TASK-5876): discovery runs against distribution metadata that the
packaging backend builds from this checkout's manifest into a disposable
directory, so a stale installed dist-info can neither hide nor fake an entry
point, and the shared environment is never reinstalled.
"""

import importlib
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import entry_points
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.bots.flows.crew.credentials import GOOGLE_PROVIDER_KEYS, is_google_llm
from parrot.clients import factory
from parrot.clients.factory import LLMFactory
from parrot.clients.google import GeminiClient, Gemini4Model, GoogleClient, GoogleGenAIClient
from parrot.memory.render import HistoryMessage
from parrot.tools.manager import ToolManager

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
DISTRIBUTION = "ai-parrot-client-google"

NEW_EXPORTS = {
    "GeminiClient",
    "Gemini4Model",
    "ManagedAgent",
    "MediaInput",
    "EnvironmentSource",
    "EnvironmentConfig",
    "ManagedAgentConfig",
    "InteractionHandle",
}
PREEXISTING_EXPORTS = {
    "GoogleGenAIClient",
    "GoogleClient",
    "GeminiLiveClient",
    "GoogleModel",
    "VertexAIModel",
    "GeminiOpenAICompatClient",
    "GEMINI_OPENAI_BASE_URL",
    "LyriaLiveSession",
    "LyriaStreamEvent",
}


def _manifest() -> Dict[str, Any]:
    """Return the parsed ``pyproject.toml`` of this distribution."""
    return tomllib.loads((PACKAGE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def manifest_metadata(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build real dist-info from a disposable copy of this checkout's package."""
    workdir = tmp_path_factory.mktemp("google-dist")
    source = workdir / "source"
    output = workdir / "metadata"
    output.mkdir()
    source.mkdir()
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(PACKAGE_ROOT / name, source / name)
    shutil.copytree(
        PACKAGE_ROOT / "src",
        source / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", "*.so"),
    )
    build = "import sys; from setuptools import build_meta; build_meta.prepare_metadata_for_build_wheel(sys.argv[1])"
    completed = subprocess.run(
        [sys.executable, "-c", build, str(output)],
        cwd=source,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return output


@pytest.fixture
def isolated_metadata(manifest_metadata: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Shadow installed metadata with the built one and force a fresh factory discovery."""
    monkeypatch.syspath_prepend(str(manifest_metadata))
    monkeypatch.setattr(factory, "SUPPORTED_CLIENTS", factory._LazyClientRegistry())
    monkeypatch.setattr(factory, "_PROVIDER_DIST", {})
    monkeypatch.setattr(factory, "_DISCOVERED", False)


def test_entry_points_cover_provider_keys(isolated_metadata: None) -> None:
    """Every exported client's provider keys load the exact class."""
    eps = {e.name: e for e in entry_points(group="parrot.clients")}
    pkg = importlib.import_module("parrot.clients.google")
    for name in pkg.__all__:
        cls = getattr(pkg, name)
        for key in getattr(cls, "provider_keys", ()):
            assert key in eps, f"'{key}' missing from parrot.clients entry points"
            assert eps[key].load() is cls, f"'{key}' entry point does not load {cls!r}"


def test_entry_points_and_crew_credentials_include_gemini(isolated_metadata: None) -> None:
    """Verify manifest, discovery, exports, factory catalogue and crew credential recognition."""
    manifest = _manifest()
    declared = manifest["project"]["entry-points"]["parrot.clients"]
    assert declared["gemini"] == "parrot.clients.google:GeminiClient"

    eps = {e.name: e for e in entry_points(group="parrot.clients")}
    assert eps["gemini"].value == declared["gemini"]
    assert eps["gemini"].dist.name == DISTRIBUTION
    assert eps["gemini"].dist.version == manifest["project"]["version"]
    assert eps["gemini"].load() is GeminiClient

    pkg = importlib.import_module("parrot.clients.google")
    assert set(pkg.__all__) == PREEXISTING_EXPORTS | NEW_EXPORTS
    assert all(hasattr(pkg, name) for name in pkg.__all__)
    assert GoogleClient is GoogleGenAIClient

    client = LLMFactory.create("gemini:gemini-4-carbon", api_key="test-key")
    assert type(client) is GeminiClient
    assert client.model == Gemini4Model.GEMINI_4_CARBON.value
    assert LLMFactory.list_models("gemini") == {
        "active": ["gemini-4-neon", "gemini-4-hydrogen", "gemini-4-carbon"],
        "deprecated": [],
    }
    assert LLMFactory.list_providers()["gemini"] == DISTRIBUTION
    for key in GeminiClient.provider_keys:
        assert LLMFactory.supported_clients()[key]() is GeminiClient

    assert "gemini" in GOOGLE_PROVIDER_KEYS
    assert is_google_llm("gemini:gemini-4-carbon")
    assert is_google_llm(GeminiClient)


async def _events(*values: SimpleNamespace) -> AsyncIterator[SimpleNamespace]:
    """Replay SDK-shaped stream events."""
    for value in values:
        yield value


@pytest.mark.asyncio
async def test_gemini_client_bot_and_factory_wiring(isolated_metadata: None) -> None:
    """Drive a factory-built client through ask and ask_stream with a real tool and rendered history."""
    cities: List[str] = []

    async def lookup_city(city: str) -> str:
        """Return the weather of a city."""
        cities.append(city)
        return f"sunny in {city}"

    manager = ToolManager()
    manager.register_tool(
        name="lookup_city",
        description="Return the weather of a city.",
        input_schema={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
        function=lookup_city,
    )
    client = LLMFactory.create("gemini:gemini-4-carbon", tool_manager=manager, api_key="test-key")
    assert type(client) is GeminiClient
    assert client.tool_manager is manager

    tool_request = SimpleNamespace(
        id="interaction-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-1", name="lookup_city", arguments={"city": "Madrid"})],
        usage=SimpleNamespace(input_tokens=2, output_tokens=3),
    )
    answer = SimpleNamespace(
        id="interaction-2",
        status="completed",
        output_text="It is sunny.",
        usage=SimpleNamespace(input_tokens=4, output_tokens=5),
    )
    sdk = MagicMock()
    sdk.aio.interactions.create = AsyncMock(side_effect=[tool_request, answer])
    client.get_client = AsyncMock(return_value=sdk)
    history = [HistoryMessage(role="user", content="Hi"), HistoryMessage(role="assistant", content="Hello")]

    message = await client.ask("Weather in Madrid?", history=history, use_tools=True)

    first = sdk.aio.interactions.create.await_args_list[0].kwargs
    second = sdk.aio.interactions.create.await_args_list[1].kwargs
    assert first["model"] == "gemini-4-carbon"
    assert [step["type"] for step in first["input"]] == ["user_input", "model_output", "user_input"]
    assert [step["content"][0]["text"] for step in first["input"]] == ["Hi", "Hello", "Weather in Madrid?"]
    assert [tool["name"] for tool in first["tools"]] == ["lookup_city"]
    assert second["previous_interaction_id"] == "interaction-1"
    assert second["input"][0]["call_id"] == "call-1"
    assert second["input"][0]["is_error"] is False
    assert "sunny in Madrid" in second["input"][0]["result"]
    assert cities == ["Madrid"]
    assert message.response == "It is sunny."
    assert message.usage.total_tokens == 14

    tool_stream = _events(
        SimpleNamespace(
            event_type="step.start",
            index=0,
            interaction=SimpleNamespace(id="stream-1"),
            step=SimpleNamespace(type="function_call", id="call-2", name="lookup_city"),
        ),
        SimpleNamespace(
            event_type="step.delta",
            index=0,
            interaction=SimpleNamespace(id="stream-1"),
            delta=SimpleNamespace(type="arguments_delta", arguments='{"city":"Lisbon"}'),
        ),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(id="stream-1", status="requires_action", usage=SimpleNamespace()),
        ),
    )
    text_stream = _events(
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="Sunny too.")),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(id="stream-2", status="completed", usage=SimpleNamespace()),
        ),
    )
    sdk.aio.interactions.create = AsyncMock(side_effect=[tool_stream, text_stream])

    streamed = [item async for item in client.ask_stream("And Lisbon?", history=history, use_tools=True)]

    first = sdk.aio.interactions.create.await_args_list[0].kwargs
    second = sdk.aio.interactions.create.await_args_list[1].kwargs
    assert first["stream"] is True
    assert [step["type"] for step in first["input"]] == ["user_input", "model_output", "user_input"]
    assert second["previous_interaction_id"] == "stream-1"
    assert second["input"][0]["call_id"] == "call-2"
    assert "sunny in Lisbon" in second["input"][0]["result"]
    assert cities == ["Madrid", "Lisbon"]
    assert streamed[:-1] == ["Sunny too."]
    assert streamed[-1].response == "Sunny too."
    assert [call.name for call in streamed[-1].tool_calls] == ["lookup_city"]
