"""Typed Gemini 4 Interactions wire conversion helpers."""

from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from .models import Gemini4Model, ManagedAgent


class MediaInput(BaseModel):
    """Typed multimodal attachment for Gemini 4 Interactions API."""

    path: Optional[Path] = None
    data: Optional[bytes] = None
    uri: Optional[str] = None
    mime_type: Optional[str] = None
    resolution: Optional[Literal["low", "medium", "high", "ultra_high"]] = None

    @model_validator(mode="after")
    def _validate_source(self) -> "MediaInput":
        """Reject conflicting sources, invalid URI schemes and inline bytes without MIME."""
        source_count = sum(source is not None for source in (self.path, self.data, self.uri))
        if source_count != 1:
            raise ValueError("Exactly one of path, data, or uri must be provided")
        if self.data is not None and not self.mime_type:
            raise ValueError("mime_type is required when data is provided")
        if self.uri is not None and not self.uri.startswith(("https://", "http://", "gs://", "files/")):
            raise ValueError("uri must use https://, http://, gs://, or files/ scheme")
        return self


class EnvironmentSource(BaseModel):
    """Inline file mounted into a remote sandbox environment."""

    type: Literal["inline"] = "inline"
    target: str
    content: str

    @model_validator(mode="after")
    def _validate_target(self) -> "EnvironmentSource":
        """Reject an empty sandbox target or parent-traversal path components."""
        if not self.target.strip():
            raise ValueError("target must not be empty")
        if ".." in self.target.replace("\\", "/").split("/"):
            raise ValueError("target must not contain parent-traversal components")
        return self


class EnvironmentConfig(BaseModel):
    """Remote sandbox environment specification for Interactions API."""

    type: Literal["remote"] = "remote"
    environment_id: Optional[str] = None
    mode: Optional[Literal["on_demand", "self_hosted"]] = None
    sources: List[EnvironmentSource] = Field(default_factory=list)
    env: Optional[Dict[str, str]] = None
    network: Optional[Dict[str, Any]] = None
    system_instruction: Optional[str] = None

    def to_wire_dict(self) -> Dict[str, Any]:
        """Serialize non-None fields to an Interactions API Environment dict."""
        return self.model_dump(mode="json", exclude_none=True)


class ManagedAgentConfig(BaseModel):
    """Managed agent invocation settings (Antigravity / Deep Research / dynamic)."""

    agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY
    agent_type: Literal["antigravity", "deep-research", "dynamic"] = "antigravity"
    model: Optional[Union[str, Gemini4Model]] = None
    max_total_tokens: Optional[int] = None
    thinking_summaries: Optional[Literal["auto", "none"]] = None

    def to_agent_config_dict(self) -> Dict[str, Any]:
        """Validate optional ``model`` against ``Gemini4Model`` and return ``agent_config`` dict."""
        agent_config: Dict[str, Any] = {"type": self.agent_type}
        if self.model is not None:
            model = self.model.value if isinstance(self.model, Gemini4Model) else self.model
            if model not in {candidate.value for candidate in Gemini4Model}:
                raise ValueError(f"Unsupported Gemini 4 model: {model}")
            agent_config["model"] = model
        if self.max_total_tokens is not None:
            agent_config["max_total_tokens"] = self.max_total_tokens
        if self.thinking_summaries is not None:
            agent_config["thinking_summaries"] = self.thinking_summaries
        return agent_config
