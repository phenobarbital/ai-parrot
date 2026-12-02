"""Typed Gemini 4 Interactions wire conversion helpers."""

import base64
import json
import mimetypes
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union

from pydantic import BaseModel, Field, model_validator

from parrot.memory.render import HistoryMessage
from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolDefinition

from .models import Gemini4Model, ManagedAgent


GEMINI4_THINKING_LEVELS: Dict[str, Tuple[str, ...]] = {
    "gemini-4-neon": ("low", "medium", "high", "xhigh"),
    "gemini-4-hydrogen": ("low", "medium", "high", "xhigh"),
    "gemini-4-carbon": ("low", "medium", "high"),
}

_DOCUMENT_MIME_TYPES_BY_SUFFIX = {
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
}
SUPPORTED_DOCUMENT_MIME_TYPES: frozenset[str] = frozenset(_DOCUMENT_MIME_TYPES_BY_SUFFIX.values())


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


def validate_gemini4_model(model: Union[str, Gemini4Model, None], *, default: str) -> str:
    """Normalize and validate that ``model`` is an active ``Gemini4Model`` value."""
    candidate = default if model is None else model
    normalized = candidate.value if isinstance(candidate, Enum) else str(candidate)
    if normalized not in GEMINI4_THINKING_LEVELS:
        raise ValueError(f"Unsupported Gemini 4 model: {normalized}")
    return normalized


def build_generation_config(
    *,
    model: str,
    thinking_level: Optional[Union[str, Any]] = None,
    thinking_summaries: Optional[Literal["auto", "none"]] = None,
    max_tokens: Optional[int] = None,
    top_p: Optional[float] = None,
    stop_sequences: Optional[Sequence[str]] = None,
    seed: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Build an Interactions API ``generation_config`` dict for a Gemini 4 model."""
    normalized_model = validate_gemini4_model(model, default=model)
    config: Dict[str, Any] = {}
    if thinking_level is not None:
        raw_level = thinking_level.value if isinstance(thinking_level, Enum) else thinking_level
        normalized_level = str(raw_level).lower()
        if normalized_level not in GEMINI4_THINKING_LEVELS[normalized_model]:
            raise ValueError(f"Thinking level {normalized_level!r} is not supported by {normalized_model}")
        config["thinking_level"] = normalized_level
    if thinking_summaries is not None:
        config["thinking_summaries"] = thinking_summaries
    if max_tokens is not None:
        config["max_output_tokens"] = max_tokens
    if top_p is not None:
        config["top_p"] = top_p
    if stop_sequences is not None:
        config["stop_sequences"] = list(stop_sequences)
    if seed is not None:
        config["seed"] = seed
    return config or None


def _infer_media_mime_type(path: Path) -> str:
    """Infer a supported MIME type from a local file path."""
    explicit_mime_type = _DOCUMENT_MIME_TYPES_BY_SUFFIX.get(path.suffix.lower())
    if explicit_mime_type:
        return explicit_mime_type
    mime_type, _ = mimetypes.guess_type(path.name)
    if mime_type is None:
        raise ValueError(f"Unsupported MIME type for {path}")
    return mime_type


def _media_block(*, data: Optional[bytes], uri: Optional[str], mime_type: str, resolution: Optional[str]) -> Dict[str, Any]:
    """Create a typed Interactions content block from inline data or a URI."""
    if mime_type in SUPPORTED_DOCUMENT_MIME_TYPES:
        content_type = "document"
    elif mime_type.startswith("image/"):
        content_type = "image"
    elif mime_type.startswith("audio/"):
        content_type = "audio"
    elif mime_type.startswith("video/"):
        content_type = "video"
    else:
        raise ValueError(f"Unsupported MIME type: {mime_type}")

    block: Dict[str, Any] = {"type": content_type, "mime_type": mime_type}
    if data is not None:
        block["data"] = base64.b64encode(data).decode("ascii")
    else:
        block["uri"] = uri
    if resolution is not None:
        block["resolution"] = resolution
    return block


def _local_media_block(path: Path, *, mime_type: Optional[str] = None, resolution: Optional[str] = None) -> Dict[str, Any]:
    """Read and encode a local media file into an Interactions content block."""
    if not path.is_file():
        raise FileNotFoundError(path)
    return _media_block(
        data=path.read_bytes(),
        uri=None,
        mime_type=mime_type or _infer_media_mime_type(path),
        resolution=resolution,
    )


def build_interaction_input(
    prompt: str,
    *,
    history: Optional[Sequence[HistoryMessage]] = None,
    files: Optional[Sequence[Union[str, Path]]] = None,
    media: Optional[Sequence[MediaInput]] = None,
) -> Union[str, List[Dict[str, Any]]]:
    """Build ``InteractionsInputParam`` from prompt, history, local files, and media items."""
    if not history and not files and not media:
        return prompt

    current_content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
    for file_path in files or ():
        current_content.append(_local_media_block(Path(file_path)))
    for item in media or ():
        if item.path is not None:
            current_content.append(
                _local_media_block(item.path, mime_type=item.mime_type, resolution=item.resolution)
            )
        elif item.data is not None:
            current_content.append(
                _media_block(data=item.data, uri=None, mime_type=item.mime_type, resolution=item.resolution)
            )
        else:
            current_content.append(
                _media_block(
                    data=None,
                    uri=item.uri,
                    mime_type=item.mime_type or _infer_media_mime_type(Path(item.uri)),
                    resolution=item.resolution,
                )
            )

    interaction_input: List[Dict[str, Any]] = []
    for message in history or ():
        interaction_input.append(
            {
                "type": "user_input" if message.role == "user" else "model_output",
                "content": [{"type": "text", "text": message.content}],
            }
        )
    interaction_input.append({"type": "user_input", "content": current_content})
    return interaction_input


def _copy_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a JSON Schema without mutating caller-owned tool definitions."""
    return json.loads(json.dumps(schema))


def build_interaction_tools(
    tool_sources: Sequence[Any],
    *,
    sanitize_name: Callable[[str], str],
    prepare_schema: Callable[[Dict[str, Any]], Dict[str, Any]],
    google_search: bool = False,
    code_execution: bool = False,
    url_context: bool = False,
    file_search_store_names: Optional[Sequence[str]] = None,
    mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Convert AI-Parrot tools and native Gemini 4 built-in tools to Interactions tool dicts."""
    tools: List[Dict[str, Any]] = []
    for tool in tool_sources:
        tool_name = tool.name
        if isinstance(tool, AbstractTool):
            full_schema = tool.get_schema()
            description = full_schema.get("description", tool.description)
            raw_schema = full_schema.get("parameters", {})
        elif isinstance(tool, ToolDefinition):
            description = tool.description
            raw_schema = tool.input_schema
        else:
            description = getattr(tool, "description", f"Tool: {tool_name}")
            raw_schema = getattr(tool, "input_schema", {}) or {}
        schema = prepare_schema(_copy_schema(raw_schema if isinstance(raw_schema, dict) else {}))
        if not schema:
            schema = {"type": "object", "properties": {}, "required": []}
        tools.append(
            {
                "type": "function",
                "name": sanitize_name(tool_name),
                "description": description,
                "parameters": schema,
            }
        )
    if google_search:
        tools.append({"type": "google_search"})
    if code_execution:
        tools.append({"type": "code_execution"})
    if url_context:
        tools.append({"type": "url_context"})
    if file_search_store_names:
        tools.append({"type": "file_search", "file_search_store_names": list(file_search_store_names)})
    for server in mcp_servers or ():
        tools.append({"type": "mcp_server", **dict(server)})
    return tools
