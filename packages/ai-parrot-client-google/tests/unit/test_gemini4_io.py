"""FEAT-937 native Gemini 4 regression tests."""

from pathlib import Path

import pytest

from parrot.clients.google.gemini4_io import (
    EnvironmentConfig,
    EnvironmentSource,
    ManagedAgentConfig,
    MediaInput,
    build_generation_config,
    build_interaction_input,
    build_interaction_tools,
    validate_gemini4_model,
)
from parrot.clients.google.models import Gemini4Model, ManagedAgent
from parrot.memory.render import HistoryMessage
from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolDefinition


class _SampleTool(AbstractTool):
    """Minimal concrete tool for native function declaration conversion."""

    name = "sample-tool"
    description = "Read a sample value"

    async def _execute(self, **kwargs: object) -> str:
        """Return deterministic output without examining inputs."""
        return "sample"


def test_media_input_validation() -> None:
    """Validate media sources, data MIME types, and permitted URI schemes."""
    for uri in (
        "https://example.test/image.png",
        "http://example.test/image.png",
        "gs://bucket/image.png",
        "files/item",
    ):
        assert MediaInput(uri=uri).uri == uri

    assert MediaInput(path=Path("image.png")).path == Path("image.png")
    assert MediaInput(data=b"image", mime_type="image/png").mime_type == "image/png"

    with pytest.raises(ValueError, match="Exactly one"):
        MediaInput()
    with pytest.raises(ValueError, match="Exactly one"):
        MediaInput(path=Path("image.png"), uri="https://example.test/image.png")
    with pytest.raises(ValueError, match="mime_type"):
        MediaInput(data=b"image")
    with pytest.raises(ValueError, match="uri must use"):
        MediaInput(uri="file:///tmp/image.png")


def test_environment_config_validation() -> None:
    """Validate sandbox targets and serialize nested sources without None fields."""
    source = EnvironmentSource(target="workspace/instructions.txt", content="Be concise.")
    wire_config = EnvironmentConfig(sources=[source], env={"MODE": "test"}).to_wire_dict()

    assert wire_config == {
        "type": "remote",
        "sources": [{"type": "inline", "target": "workspace/instructions.txt", "content": "Be concise."}],
        "env": {"MODE": "test"},
    }

    with pytest.raises(ValueError, match="must not be empty"):
        EnvironmentSource(target="   ", content="content")
    with pytest.raises(ValueError, match="parent-traversal"):
        EnvironmentSource(target="workspace/../secret.txt", content="content")


def test_managed_agent_config_validation() -> None:
    """Serialize managed-agent options and reject inactive Gemini model names."""
    config = ManagedAgentConfig(
        agent=ManagedAgent.DEEP_RESEARCH,
        agent_type="deep-research",
        model=Gemini4Model.GEMINI_4_CARBON,
        max_total_tokens=4096,
        thinking_summaries="auto",
    )

    assert config.to_agent_config_dict() == {
        "type": "deep-research",
        "model": "gemini-4-carbon",
        "max_total_tokens": 4096,
        "thinking_summaries": "auto",
    }
    assert ManagedAgentConfig(model="gemini-4-neon").to_agent_config_dict() == {
        "type": "antigravity",
        "model": "gemini-4-neon",
    }
    with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
        ManagedAgentConfig(model="gemini-4-argon").to_agent_config_dict()


def test_validate_gemini4_model_rejects_argon_and_legacy() -> None:
    """Accept only the active Gemini 4 model IDs."""
    assert validate_gemini4_model(None, default="gemini-4-neon") == "gemini-4-neon"
    assert (
        validate_gemini4_model(Gemini4Model.GEMINI_4_CARBON, default="gemini-4-neon")
        == "gemini-4-carbon"
    )
    for model in ("gemini-4-argon", "gemini-3.8-flash", "gemini-2.5-flash"):
        with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
            validate_gemini4_model(model, default="gemini-4-neon")


def test_build_generation_config_thinking_levels() -> None:
    """Validate thinking levels and omit unsupported legacy settings."""
    config = build_generation_config(
        model="gemini-4-neon",
        thinking_level="xhigh",
        thinking_summaries="auto",
        max_tokens=1024,
        top_p=0.8,
        stop_sequences=("END",),
        seed=7,
    )

    assert config == {
        "thinking_level": "xhigh",
        "thinking_summaries": "auto",
        "max_output_tokens": 1024,
        "top_p": 0.8,
        "stop_sequences": ["END"],
        "seed": 7,
    }
    assert build_generation_config(model="gemini-4-carbon") is None
    for model, level in (("gemini-4-carbon", "xhigh"), ("gemini-4-neon", "minimal")):
        with pytest.raises(ValueError, match="Thinking level"):
            build_generation_config(model=model, thinking_level=level)


def test_build_interaction_input_multimodal_and_office(tmp_path: Path) -> None:
    """Encode supported local media while preserving history and URI resolution."""
    image_path = tmp_path / "sample.png"
    image_path.write_bytes(b"png-bytes")
    document_paths = []
    for extension in ("pdf", "csv", "doc", "docx", "dotx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp"):
        path = tmp_path / f"sample.{extension}"
        path.write_bytes(b"document-bytes")
        document_paths.append(path)
    history = [
        HistoryMessage(role="user", content="Earlier question"),
        HistoryMessage(role="assistant", content="Answer"),
    ]

    interaction_input = build_interaction_input(
        "Current question",
        history=history,
        files=[image_path, *document_paths],
        media=[
            MediaInput(data=b"audio-bytes", mime_type="audio/wav", resolution="high"),
            MediaInput(uri="https://example.test/video.mp4", resolution="low"),
        ],
    )

    assert interaction_input[:2] == [
        {"type": "user_input", "content": [{"type": "text", "text": "Earlier question"}]},
        {"type": "model_output", "content": [{"type": "text", "text": "Answer"}]},
    ]
    current_content = interaction_input[-1]["content"]
    assert current_content[0] == {"type": "text", "text": "Current question"}
    assert current_content[1]["type"] == "image"
    assert {block["type"] for block in current_content[2:14]} == {"document"}
    assert current_content[14]["resolution"] == "high"
    assert current_content[15] == {
        "type": "video",
        "mime_type": "video/mp4",
        "uri": "https://example.test/video.mp4",
        "resolution": "low",
    }
    assert history[0].content == "Earlier question"
    with pytest.raises(FileNotFoundError):
        build_interaction_input("question", files=[tmp_path / "missing.pdf"])
    unsupported_path = tmp_path / "unsupported.txt"
    unsupported_path.write_text("text")
    with pytest.raises(ValueError, match="Unsupported MIME type"):
        build_interaction_input("question", files=[unsupported_path])


def test_build_interaction_tools_and_builtins() -> None:
    """Convert tools without mutating JSON Schema and append each native built-in."""
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {}}
    definition = ToolDefinition(
        name="weather-report",
        description="Get weather",
        input_schema=schema,
        function=lambda: None,
    )

    tools = build_interaction_tools(
        [_SampleTool(), definition],
        sanitize_name=lambda name: name.replace("-", "_"),
        prepare_schema=lambda value: {**value, "additionalProperties": False},
        google_search=True,
        code_execution=True,
        url_context=True,
        file_search_store_names=["stores/one"],
        mcp_servers=[{"name": "local", "url": "https://example.test/mcp"}],
    )

    assert tools[0]["name"] == "sample_tool"
    assert tools[1] == {
        "type": "function",
        "name": "weather_report",
        "description": "Get weather",
        "parameters": {**schema, "additionalProperties": False},
    }
    assert schema == {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {}}
    assert [tool["type"] for tool in tools[2:]] == [
        "google_search",
        "code_execution",
        "url_context",
        "file_search",
        "mcp_server",
    ]
    assert tools[-2]["file_search_store_names"] == ["stores/one"]
