"""FEAT-937 native Gemini 4 regression tests."""

from pathlib import Path

import pytest

from parrot.clients.google.gemini4_io import (
    EnvironmentConfig,
    EnvironmentSource,
    ManagedAgentConfig,
    MediaInput,
)
from parrot.clients.google.models import Gemini4Model, ManagedAgent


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
