"""Typed Gemini 4 Interactions wire conversion helpers."""

import base64
import json
import mimetypes
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator

from parrot.memory.render import HistoryMessage
from parrot.models.basic import CompletionUsage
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
#: Largest media item sent inline; bigger content must be referenced by URI.
MAX_INLINE_MEDIA_BYTES = 20 * 1024 * 1024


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


def managed_agent_type(agent: str) -> str:
    """Derive the ``agent_config`` type from a managed-agent identifier."""
    for known in ("antigravity", "deep-research"):
        if known in agent:
            return known
    return "dynamic"


class ManagedAgentConfig(BaseModel):
    """Managed agent invocation settings (Antigravity / Deep Research / dynamic)."""

    agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY
    agent_type: Optional[Literal["antigravity", "deep-research", "dynamic"]] = None
    model: Optional[Union[str, Gemini4Model]] = None
    max_total_tokens: Optional[int] = None
    thinking_summaries: Optional[Literal["auto", "none"]] = None

    def to_agent_config_dict(self) -> Dict[str, Any]:
        """Validate optional ``model`` against ``Gemini4Model`` and return ``agent_config`` dict."""
        agent = self.agent.value if isinstance(self.agent, ManagedAgent) else str(self.agent)
        agent_config: Dict[str, Any] = {"type": self.agent_type or managed_agent_type(agent)}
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


def _check_inline_size(size: int) -> None:
    """Reject media too large to be sent inline."""
    if size > MAX_INLINE_MEDIA_BYTES:
        raise ValueError(
            f"Media of {size} bytes exceeds the inline limit of {MAX_INLINE_MEDIA_BYTES}; "
            "upload it and pass its URI instead"
        )


def _uri_mime_type(uri: str) -> str:
    """Infer the MIME type of a media URI, which the provider content block type depends on."""
    try:
        return _infer_media_mime_type(Path(urlsplit(uri).path))
    except ValueError as exc:
        raise ValueError(f"mime_type is required for uri {uri!r}: it has no recognised file extension") from exc


def _media_block(
    *, data: Optional[bytes], uri: Optional[str], mime_type: str, resolution: Optional[str]
) -> Dict[str, Any]:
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
        _check_inline_size(len(data))
        block["data"] = base64.b64encode(data).decode("ascii")
    else:
        block["uri"] = uri
    if resolution is not None:
        block["resolution"] = resolution
    return block


def _local_media_block(
    path: Path, *, mime_type: Optional[str] = None, resolution: Optional[str] = None
) -> Dict[str, Any]:
    """Read and encode a local media file into an Interactions content block."""
    if not path.is_file():
        raise FileNotFoundError(path)
    _check_inline_size(path.stat().st_size)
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
            current_content.append(_local_media_block(item.path, mime_type=item.mime_type, resolution=item.resolution))
        elif item.data is not None:
            current_content.append(
                _media_block(data=item.data, uri=None, mime_type=item.mime_type, resolution=item.resolution)
            )
        else:
            current_content.append(
                _media_block(
                    data=None,
                    uri=item.uri,
                    mime_type=item.mime_type or _uri_mime_type(item.uri),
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


class InteractionHandle(BaseModel):
    """Normalized snapshot of an Interactions API resource."""

    id: str
    status: str
    model: Optional[str] = None
    agent: Optional[str] = None
    environment_id: Optional[str] = None
    previous_interaction_id: Optional[str] = None
    continuation_token: Optional[str] = None
    continuation_ids: List[str] = Field(default_factory=list)
    output_text: Optional[str] = None
    usage: Optional[CompletionUsage] = None
    errors: List[Dict[str, Any]] = Field(default_factory=list)


class ParsedSSEEvent(BaseModel):
    """Normalized record extracted from a v3.6.1 ``InteractionSSEEvent``."""

    event_type: str
    event_id: Optional[str] = None
    interaction_id: Optional[str] = None
    status: Optional[str] = None
    text_delta: Optional[str] = None
    thought_delta: Optional[str] = None
    thought_signature: Optional[str] = None
    media_delta: Optional[Dict[str, Any]] = None
    function_calls: List[Dict[str, Any]] = Field(default_factory=list)
    usage: Optional[CompletionUsage] = None
    is_terminal: bool = False
    error_message: Optional[str] = None


_TERMINAL_INTERACTION_STATUSES = frozenset(
    {"completed", "requires_action", "incomplete", "failed", "cancelled", "budget_exceeded"}
)


def _value(source: Any, *names: str, default: Any = None) -> Any:
    """Read the first present field from an SDK object or mapping."""
    for name in names:
        if isinstance(source, dict):
            if name in source:
                return source[name]
        elif hasattr(source, name):
            value = getattr(source, name)
            if value is not None:
                return value
    return default


def _as_dict(value: Any) -> Dict[str, Any]:
    """Convert a provider value to a detached dictionary where possible."""
    if isinstance(value, dict):
        return dict(value)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(exclude_none=True)
        if isinstance(dumped, dict):
            return dumped
    values = getattr(value, "__dict__", None)
    if isinstance(values, dict):
        return {key: item for key, item in values.items() if not key.startswith("_") and item is not None}
    return {}


def _count(source: Any, *names: str) -> int:
    """Return the first provider counter as an integer, treating absent values as zero."""
    value = _value(source, *names)
    try:
        return int(value) if value is not None else 0
    except (TypeError, ValueError):
        return 0


def _items(value: Any) -> List[Any]:
    """Normalize a provider scalar or sequence into a list without splitting strings."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _media_output(value: Any, media_type: str) -> Dict[str, Any]:
    """Normalize an output media value while retaining provider-defined fields."""
    result = _as_dict(value)
    if not result:
        result = {"data": value}
    result.setdefault("type", media_type)
    return result


def _function_call(value: Any) -> Dict[str, Any]:
    """Normalize a function-call step while preserving its provider arguments."""
    result = _as_dict(value)
    result.pop("type", None)
    provider_id = result.pop("id", None)
    call_id = _value(value, "call_id", "id", default=provider_id)
    if call_id is not None:
        result.setdefault("call_id", str(call_id))
    name = _value(value, "name", "function_name")
    if name is not None:
        result.setdefault("name", str(name))
    arguments = _value(value, "arguments", "args", "input")
    if arguments is not None:
        result.setdefault("arguments", arguments)
    return result


def extract_interaction_usage(usage_obj: Any, *, total_time: Optional[float] = None) -> CompletionUsage:
    """Map ``interactions.Usage`` to ``CompletionUsage`` including cache and thought tokens."""
    raw_usage = _as_dict(usage_obj)
    prompt_tokens = _count(usage_obj, "input_tokens", "total_input_tokens", "prompt_tokens", "prompt_token_count")
    completion_tokens = _count(
        usage_obj, "output_tokens", "total_output_tokens", "completion_tokens", "output_token_count"
    )
    cache_read_tokens = _count(
        usage_obj,
        "cache_read_tokens",
        "cached_input_tokens",
        "cached_content_tokens",
        "cached_content_token_count",
        "total_cached_tokens",
    )
    reasoning_output_tokens = _count(
        usage_obj,
        "reasoning_output_tokens",
        "thought_tokens",
        "thought_token_count",
        "total_thought_tokens",
    )
    total_tokens = _count(usage_obj, "total_tokens", "total_token_count") or (prompt_tokens + completion_tokens)
    provider_total_time = _value(usage_obj, "total_time")
    return CompletionUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        total_time=total_time if total_time is not None else provider_total_time,
        cache_read_tokens=cache_read_tokens,
        reasoning_output_tokens=reasoning_output_tokens,
        extra_usage=raw_usage,
    )


def extract_interaction_outputs(
    interaction: Any,
) -> Tuple[str, Optional[str], List[Dict[str, Any]], List[Dict[str, Any]], CompletionUsage]:
    """Extract ``(text, reasoning, function_calls, media_outputs, usage)`` from an ``Interaction``."""
    text_parts: List[str] = []
    thought_parts: List[str] = []
    function_calls: List[Dict[str, Any]] = []
    media_outputs: List[Dict[str, Any]] = []
    for step in _items(_value(interaction, "steps")):
        step_type = _value(step, "type", "step_type")
        content = _value(step, "content", "output", "delta")
        if step_type == "function_call":
            function_calls.append(_function_call(_value(step, "function_call", default=step)))
            continue
        if step_type == "thought":
            thought = _value(step, "thought_summary", "summary", "text", "content")
            if isinstance(thought, str):
                thought_parts.append(thought)
            else:
                for item in _items(thought):
                    summary_text = _value(item, "text")
                    if isinstance(summary_text, str):
                        thought_parts.append(summary_text)
            continue
        if step_type != "model_output":
            continue
        for item in _items(content):
            item_type = _value(item, "type")
            if item_type == "function_call":
                function_calls.append(_function_call(item))
            elif item_type in {"image", "audio", "video"}:
                media_outputs.append(_media_output(item, item_type))
            else:
                output_text = _value(item, "text", "output_text")
                if isinstance(output_text, str):
                    text_parts.append(output_text)

    if not text_parts:
        output_text = _value(interaction, "output_text")
        if isinstance(output_text, str):
            text_parts.append(output_text)
    for media_type in ("image", "audio", "video"):
        if not any(item.get("type") == media_type for item in media_outputs):
            for item in _items(_value(interaction, f"output_{media_type}")):
                media_outputs.append(_media_output(item, media_type))

    usage = extract_interaction_usage(_value(interaction, "usage"))
    return "".join(text_parts), "".join(thought_parts) or None, function_calls, media_outputs, usage


def interaction_to_handle(interaction: Any) -> InteractionHandle:
    """Convert a raw SDK ``Interaction`` into a validated ``InteractionHandle``."""
    output_text, _, _, _, usage = extract_interaction_outputs(interaction)
    environment = _value(interaction, "environment")
    raw_errors = _items(_value(interaction, "errors", "error"))
    return InteractionHandle(
        id=str(_value(interaction, "id", "interaction_id", default="")),
        status=str(_value(interaction, "status", default="")),
        model=_value(interaction, "model"),
        agent=_value(interaction, "agent"),
        environment_id=_value(interaction, "environment_id") or _value(environment, "id", "environment_id"),
        previous_interaction_id=_value(interaction, "previous_interaction_id"),
        continuation_token=_value(interaction, "continuation_token"),
        continuation_ids=[str(item) for item in _items(_value(interaction, "continuation_ids"))],
        output_text=output_text or None,
        usage=usage if _value(interaction, "usage") is not None else None,
        errors=[_as_dict(error) or {"message": str(error)} for error in raw_errors],
    )


def parse_sse_event(event: Any) -> ParsedSSEEvent:
    """Normalize a v3.6.1 ``InteractionSSEEvent`` into a ``ParsedSSEEvent``.

    Streamed function calls arrive in pieces. A ``step.start`` entry in ``function_calls`` carries
    ``call_id``, ``name``, the initial ``arguments`` and the step ``index``. Each following
    ``arguments_delta`` yields ``{"index": ..., "arguments_delta": <JSON fragment>}``; the consumer
    concatenates the fragments of one ``index`` and decodes them as that call's arguments.
    """
    event_type = str(_value(event, "event_type", "type", "event", default=""))
    interaction = _value(event, "interaction")
    step = _value(event, "step")
    delta = _value(event, "delta")
    status = _value(interaction, "status") or _value(event, "status")
    text_delta: Optional[str] = None
    thought_delta: Optional[str] = None
    function_calls: List[Dict[str, Any]] = []
    thought_signature: Optional[str] = None
    media_delta: Optional[Dict[str, Any]] = None
    if event_type == "step.delta":
        delta_type = _value(delta, "type")
        if delta_type == "thought_signature":
            thought_signature = _value(delta, "signature")
        elif delta_type in ("image", "audio", "video"):
            media_delta = _media_output(delta, delta_type)
        text = _value(delta, "text", "output_text") or _value(step, "text", "output_text")
        thought = _value(delta, "thought_summary", "thought") or _value(step, "thought_summary", "thought")
        if thought is None and _value(delta, "type") == "thought_summary":
            thought = _value(_value(delta, "content"), "text")
        text_delta = text if isinstance(text, str) else None
        thought_delta = thought if isinstance(thought, str) else None
    index = _value(event, "index")
    if _value(step, "type", "step_type") == "function_call":
        call = _function_call(_value(step, "function_call", default=step))
        if index is not None:
            call["index"] = index
        function_calls.append(call)
    if event_type == "step.delta" and _value(delta, "type") == "arguments_delta":
        function_calls.append({"index": index, "arguments_delta": _value(delta, "arguments", default="") or ""})
    usage_obj = _value(interaction, "usage") or _value(event, "usage")
    error = _value(event, "error")
    error_message = _value(error, "message") if error is not None else _value(event, "error_message", "message")
    return ParsedSSEEvent(
        event_type=event_type,
        event_id=_value(event, "event_id", "id"),
        interaction_id=_value(interaction, "id", "interaction_id") or _value(event, "interaction_id"),
        status=status,
        text_delta=text_delta,
        thought_delta=thought_delta,
        thought_signature=thought_signature,
        media_delta=media_delta,
        function_calls=function_calls,
        usage=extract_interaction_usage(usage_obj) if usage_obj is not None else None,
        is_terminal=event_type == "error"
        or (event_type == "interaction.completed" and status in _TERMINAL_INTERACTION_STATUSES),
        error_message=error_message,
    )
