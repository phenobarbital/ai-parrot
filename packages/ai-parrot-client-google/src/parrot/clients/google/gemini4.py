"""Gemini 4 native asynchronous Interactions client."""

import asyncio
import contextlib
import json
import mimetypes
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union

from google.genai import errors as genai_errors

from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError
from parrot.memory.render import HistoryMessage
from parrot.models import AIMessage, CompletionUsage, StructuredOutputConfig, ToolCall
from parrot.models.responses import InvokeResult

from . import gemini4_io
from .client import GoogleGenAIClient
from .gemini4_io import EnvironmentConfig, ManagedAgentConfig, MediaInput
from .models import Gemini4Model, ManagedAgent


class GeminiClient(GoogleGenAIClient):
    """Gemini 4 native asynchronous Interactions client."""

    client_type: str = "gemini"
    client_name: str = "gemini"
    provider_keys: tuple[str, ...] = ("gemini",)
    models: type[Gemini4Model] = Gemini4Model
    _default_model: str = Gemini4Model.GEMINI_4_NEON.value
    _fallback_model: str = Gemini4Model.GEMINI_4_HYDROGEN.value
    _lightweight_model: str = Gemini4Model.GEMINI_4_HYDROGEN.value
    supports_enforced_request_tools: bool = True
    _NATIVE_REQUEST_FIELDS: frozenset[str] = frozenset(
        {
            "agent",
            "agent_config",
            "cached_content",
            "extra_body",
            "extra_headers",
            "extra_query",
            "labels",
            "response_modalities",
            "safety_settings",
            "service_tier",
            "webhook_config",
        }
    )

    def __init__(
        self,
        model: Optional[Union[str, Gemini4Model]] = None,
        *,
        thinking_level: Optional[Union[str, Any]] = None,
        thinking_summaries: Optional[Literal["auto", "none"]] = None,
        automatic_continuation: bool = True,
        store: bool = True,
        **kwargs: Any,
    ) -> None:
        """Initialize a Gemini-4-only client.

        Args:
            model: Active Gemini 4 model, or ``None`` for Gemini 4 Neon.
            thinking_level: Optional Gemini 4 reasoning depth.
            thinking_summaries: Optional provider thinking-summary setting.
            automatic_continuation: Default continuation behavior for requests.
            store: Default provider interaction persistence behavior.
            **kwargs: Google client configuration.
        """
        resolved_model = gemini4_io.validate_gemini4_model(model, default=self._default_model)
        gemini4_io.build_generation_config(
            model=resolved_model,
            thinking_level=thinking_level,
            thinking_summaries=thinking_summaries,
        )
        super().__init__(model=resolved_model, thinking_level=thinking_level, **kwargs)
        self._explicit_model = model is not None
        self.thinking_summaries = thinking_summaries
        self.automatic_continuation = automatic_continuation
        self.store = store

    def _resolve_invoke_model(self, model: Optional[str] = None) -> str:
        """Prefer the lightweight model unless a model was selected explicitly."""
        if model is None and not self._explicit_model:
            return self._lightweight_model
        return super()._resolve_invoke_model(model)

    def _native_request_fields(self, extra: Dict[str, Any]) -> Dict[str, Any]:
        """Keep native request fields and drop framework-only keyword arguments."""
        dropped = sorted(set(extra) - self._NATIVE_REQUEST_FIELDS)
        if dropped:
            self.logger.debug("Gemini request ignores non-native arguments: %s", ", ".join(dropped))
        return {key: value for key, value in extra.items() if key in self._NATIVE_REQUEST_FIELDS}

    @staticmethod
    def _interaction_dict(value: Any) -> Dict[str, Any]:
        """Return a JSON-ready representation of an SDK response object."""
        if isinstance(value, dict):
            return dict(value)
        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            dumped = model_dump(exclude_none=True)
            if isinstance(dumped, dict):
                return dumped
        values = getattr(value, "__dict__", None)
        if isinstance(values, dict):
            return {key: item for key, item in values.items() if not key.startswith("_")}
        return {"value": str(value)}

    @classmethod
    def _plain_response_value(cls, value: Any) -> Any:
        """Convert an SDK response object and its nested values to plain containers."""
        if isinstance(value, dict):
            return {key: cls._plain_response_value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls._plain_response_value(item) for item in value]
        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            return cls._plain_response_value(model_dump(mode="json", exclude_none=True))
        values = getattr(value, "__dict__", None)
        if isinstance(values, dict):
            return {key: cls._plain_response_value(item) for key, item in values.items() if not key.startswith("_")}
        return value

    @staticmethod
    def _validate_environment_id(environment_id: str) -> str:
        """Validate and return a non-empty remote environment identifier."""
        if not isinstance(environment_id, str) or not environment_id.strip():
            raise ValueError("environment_id must not be empty")
        return environment_id

    @staticmethod
    def _validate_remote_path(remote_path: str) -> str:
        """Validate a remote path before crossing the sandbox filesystem boundary."""
        if not isinstance(remote_path, str) or not remote_path.strip():
            raise ValueError("remote_path must not be empty")
        normalized = remote_path.replace("\\", "/")
        if "\x00" in normalized:
            raise ValueError("remote_path must not contain a NUL byte")
        if ".." in normalized.split("/"):
            raise ValueError("remote_path must not contain parent-traversal components")
        return remote_path

    @classmethod
    def _plain_file_list(cls, value: Any) -> List[Dict[str, Any]]:
        """Normalize an SDK file-list response into a list of dictionaries."""
        plain_value = cls._plain_response_value(value)
        if isinstance(plain_value, dict):
            plain_files = plain_value.get("files") or []
        elif isinstance(plain_value, list):
            plain_files = plain_value
        else:
            plain_files = []
        return [item if isinstance(item, dict) else {"value": item} for item in plain_files]

    async def _reserve_interaction_budget(
        self,
        payload: Dict[str, Any],
        *,
        max_tokens: Optional[int],
    ) -> None:
        """Reserve the exact serialized native request before it reaches the SDK."""
        generation_budget = self.generation_budget
        if generation_budget is None:
            return
        output_tokens = generation_budget.max_output_tokens if max_tokens is None else max_tokens
        output_tokens = min(output_tokens, generation_budget.max_output_tokens)
        if "agent" not in payload:
            payload["generation_config"] = {
                **(payload.get("generation_config") or {}),
                "max_output_tokens": output_tokens,
            }
        request_bytes = len(
            json.dumps(
                payload,
                default=self._budget_json_default,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        )
        await generation_budget.reserve(request_bytes=request_bytes, output_tokens=output_tokens)

    async def _build_interaction_input(
        self,
        prompt: str,
        *,
        history: Optional[Sequence[HistoryMessage]],
        files: Optional[List[Union[str, Path]]],
        media: Optional[Sequence[gemini4_io.MediaInput]],
    ) -> Union[str, List[Dict[str, Any]]]:
        """Build input without doing local file reads on the event loop."""
        reads_local_file = bool(files) or any(item.path is not None for item in media or ())
        if reads_local_file:
            return await asyncio.to_thread(
                gemini4_io.build_interaction_input,
                prompt,
                history=history,
                files=files,
                media=media,
            )
        return gemini4_io.build_interaction_input(prompt, history=history, files=files, media=media)

    @staticmethod
    def _raise_on_failed_status(interaction: Any) -> None:
        """Raise ``InvokeError`` for an interaction the provider failed or cancelled."""
        status = getattr(interaction, "status", None)
        if status in ("failed", "cancelled"):
            raise InvokeError(f"Gemini interaction ended with status {status!r}")

    @staticmethod
    def _with_turn_id(message: AIMessage, turn_id: Optional[str]) -> AIMessage:
        """Stamp the caller's turn id on a response."""
        if turn_id is not None:
            message.turn_id = turn_id
        return message

    @staticmethod
    def _wire_tool_result(value: Any) -> str:
        """Encode a tool result as the string form of ``FunctionResultStep.result``."""
        if isinstance(value, str):
            return value
        return json.dumps(
            value,
            default=lambda item: item.model_dump(mode="json") if hasattr(item, "model_dump") else str(item),
            ensure_ascii=False,
        )

    def _resolve_function_sources(self, tools: Optional[Sequence[Any]]) -> List[Any]:
        """Merge request-scoped and registered tools; an explicit empty list means no function tools.

        Request-scoped tools win over registered tools of the same name. Raw wire dictionaries passed in
        ``tools`` are appended unchanged.
        """
        if tools is not None and not tools:
            return []
        merged: Dict[str, Any] = dict(self._current_request_tools())
        for tool in self.tool_manager.all_tools():
            merged.setdefault(tool.name, tool)
        return [*merged.values(), *(tool for tool in tools or () if isinstance(tool, dict))]

    def _build_response_format(self, output_config: Optional[StructuredOutputConfig]) -> Optional[Dict[str, Any]]:
        """Return the native JSON Schema response format without changing references."""
        if output_config is None:
            return None
        return {"type": "text", "mime_type": "application/json", "schema": output_config.get_schema()}

    def _build_tools(
        self,
        tool_sources: Sequence[Any],
        *,
        google_search: bool,
        code_execution: bool,
        url_context: bool,
        file_search_store_names: Optional[List[str]],
        mcp_servers: Optional[Sequence[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        """Convert registered tool objects and preserve caller-provided wire dicts."""
        object_sources = [source for source in tool_sources if not isinstance(source, dict)]
        raw_tools = [dict(source) for source in tool_sources if isinstance(source, dict)]
        converted = gemini4_io.build_interaction_tools(
            object_sources,
            sanitize_name=self._register_sanitized_name,
            prepare_schema=self._prepare_tool_json_schema,
            google_search=google_search,
            code_execution=code_execution,
            url_context=url_context,
            file_search_store_names=file_search_store_names,
            mcp_servers=mcp_servers,
        )
        return [*converted, *raw_tools]

    @staticmethod
    @contextlib.asynccontextmanager
    async def _closing_stream(stream: Any) -> AsyncIterator[Any]:
        """Close an SDK ``AsyncStream`` (``close()``) or an async generator (``aclose()``) on exit."""
        try:
            yield stream
        finally:
            closer = getattr(stream, "close", None) or getattr(stream, "aclose", None)
            if closer is not None:
                await closer()

    def _message_from_interaction(
        self,
        *,
        prompt: str,
        model: str,
        interaction: Any,
        text: str,
        reasoning: Optional[str],
        usage: CompletionUsage,
        tool_calls: List[ToolCall],
        output_config: Optional[StructuredOutputConfig],
    ) -> AIMessage:
        """Normalize a completed or background interaction into an AI message."""
        scrubbed_text = self._maybe_scrub(text, tool_name="gemini_client")
        interaction_id = getattr(interaction, "id", None) or getattr(interaction, "interaction_id", None)
        status = getattr(interaction, "status", None)
        return AIMessage(
            input=prompt,
            output=scrubbed_text,
            response=scrubbed_text,
            is_structured=output_config is not None,
            model=model,
            provider=self.client_name,
            usage=usage,
            reasoning=self._maybe_scrub(reasoning, tool_name="gemini_client") if reasoning else None,
            finish_reason=status,
            tool_calls=tool_calls,
            raw_response=self._interaction_dict(interaction),
            metadata={"interaction_id": interaction_id, "status": status},
        )

    @staticmethod
    def _replay_input(interaction_input: Union[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        """Normalize an initial interaction input into stateless replay steps."""
        if isinstance(interaction_input, list):
            return list(interaction_input)
        return [{"type": "user_input", "content": [{"type": "text", "text": interaction_input}]}]

    def _interaction_steps_for_replay(self, interaction: Any) -> List[Dict[str, Any]]:
        """Return provider output steps suitable for a later stateless request."""
        steps = getattr(interaction, "steps", None)
        if isinstance(interaction, dict):
            steps = interaction.get("steps", steps)
        return [self._interaction_dict(step) for step in steps or ()]

    async def _execute_interaction_tool_calls(
        self,
        function_calls: Sequence[Dict[str, Any]],
        *,
        interaction_id: Optional[str],
        model: str,
        tool_context: Optional[Dict[str, Any]] = None,
    ) -> tuple[List[ToolCall], List[Dict[str, Any]]]:
        """Execute native function calls and serialize their redacted results."""
        tool_calls: List[ToolCall] = []
        function_results: List[Dict[str, Any]] = []
        for function_call in function_calls:
            call_id = str(function_call.get("call_id", ""))
            tool_name = str(function_call.get("name", ""))
            parameters = function_call.get("arguments", {})
            if isinstance(parameters, str):
                try:
                    parameters = json.loads(parameters)
                except json.JSONDecodeError as exc:
                    raise InvokeError(f"Gemini function call {tool_name!r} has invalid JSON arguments") from exc
            if not isinstance(parameters, dict):
                raise InvokeError(f"Gemini function call {tool_name!r} has non-object arguments")
            tool_call = ToolCall(id=call_id, name=tool_name, arguments=parameters)
            try:
                result = await self._execute_tool(tool_name, parameters, tool_context=tool_context)
            except HumanInteractionInterrupt as exc:
                exc.state = {
                    **(getattr(exc, "state", None) or {}),
                    "model": model,
                    "interaction_id": interaction_id,
                    "provider_interaction_id": interaction_id,
                    "tool_call_id": call_id,
                    "tool_name": tool_name,
                }
                exc.tool_call_id = call_id
                raise
            except Exception as exc:
                error = self._maybe_scrub(str(exc), tool_name=tool_name)
                tool_call.error = str(error)
                function_results.append(
                    {
                        "type": "function_result",
                        "call_id": call_id,
                        "name": tool_name,
                        "result": self._wire_tool_result(error),
                        "is_error": True,
                    }
                )
            else:
                tool_call.result = self._maybe_scrub(result, tool_name=tool_name)
                function_results.append(
                    {
                        "type": "function_result",
                        "call_id": call_id,
                        "name": tool_name,
                        "result": self._wire_tool_result(tool_call.result),
                        "is_error": False,
                    }
                )
            tool_calls.append(tool_call)
        return tool_calls, function_results

    async def ask(
        self,
        prompt: str,
        model: Optional[Union[str, Gemini4Model]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[gemini4_io.MediaInput]] = None,
        system_prompt: Optional[str] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: Optional[bool] = None,
        use_thinking: Optional[bool] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        previous_interaction_id: Optional[str] = None,
        environment: Optional[Union[str, gemini4_io.EnvironmentConfig]] = None,
        background: bool = False,
        store: Optional[bool] = None,
        automatic_continuation: Optional[bool] = None,
        return_partial_on_interrupt: bool = False,
        google_search: bool = False,
        code_execution: bool = False,
        url_context: bool = False,
        file_search_store_names: Optional[List[str]] = None,
        mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
        max_iterations: int = 15,
        stop_tools: Optional[set] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> AIMessage:
        """Send a prompt through the native asynchronous Interactions API.

        Args:
            prompt: User prompt for the first request.
            model: Active Gemini 4 override.
            max_tokens: Optional output-token ceiling.
            temperature: Accepted for interface compatibility; Gemini 4 does not send it.
            files: Local attachment paths.
            media: Typed multimodal attachments.
            system_prompt: Provider system instruction.
            structured_output: Optional structured output schema.
            history: Already-rendered conversation history.
            tools: Tools scoped to this request, including an explicit empty list.
            use_tools: Whether tools are available; ``None`` follows ``enable_tools`` or a non-empty ``tools``.
            use_thinking: Retained for caller compatibility.
            thinking_level: Per-call Gemini 4 thinking level.
            previous_interaction_id: Interaction to continue.
            environment: Native environment reference.
            background: Request server-managed background execution.
            store: Override interaction persistence.
            automatic_continuation: Override native continuation behavior.
            return_partial_on_interrupt: Return rather than re-raise a continuation interruption.
            google_search: Include the native Google Search tool.
            code_execution: Include the native code-execution tool.
            url_context: Include the native URL-context tool.
            file_search_store_names: Optional file-search store names.
            mcp_servers: Optional native MCP server definitions.
            max_iterations: Maximum function-call rounds.
            stop_tools: Tool names after which declarations are disabled.
            timeout: SDK request timeout.
            **kwargs: Additional supported native request fields.
        """
        del temperature, use_thinking
        turn_id = kwargs.pop("turn_id", None)
        request_tools_token = self.bind_request_tools(tools)
        try:
            resolved_model = gemini4_io.validate_gemini4_model(
                model if model is not None else self.model,
                default=self._default_model,
            )
            resolved_max_tokens = self._resolve_max_tokens(max_tokens=max_tokens, model=resolved_model)
            generation_config = gemini4_io.build_generation_config(
                model=resolved_model,
                thinking_level=thinking_level if thinking_level is not None else self.thinking_level,
                thinking_summaries=self.thinking_summaries,
                max_tokens=resolved_max_tokens,
            )
            output_config = self._get_structured_config(structured_output)
            response_format = self._build_response_format(output_config)
            interaction_input = await self._build_interaction_input(
                prompt,
                history=history,
                files=files,
                media=media,
            )
            functions_enabled = use_tools if use_tools is not None else bool(tools) or self.enable_tools
            active_tools = self._build_tools(
                self._resolve_function_sources(tools) if functions_enabled else (),
                google_search=google_search if use_tools is not False else False,
                code_execution=code_execution if use_tools is not False else False,
                url_context=url_context if use_tools is not False else False,
                file_search_store_names=file_search_store_names if use_tools is not False else None,
                mcp_servers=mcp_servers if use_tools is not False else None,
            )
            effective_store = True if background else self.store if store is None else store
            effective_continuation = (
                True
                if background
                else self.automatic_continuation if automatic_continuation is None else automatic_continuation
            )
            environment_value: Any = (
                environment.to_wire_dict() if isinstance(environment, gemini4_io.EnvironmentConfig) else environment
            )
            base_payload: Dict[str, Any] = {
                "model": resolved_model,
                "input": interaction_input,
                "store": effective_store,
                "automatic_continuation": effective_continuation,
                "background": background,
            }
            if active_tools:
                base_payload["tools"] = active_tools
            if generation_config is not None:
                base_payload["generation_config"] = generation_config
            if response_format is not None:
                base_payload["response_format"] = response_format
            if system_prompt is not None:
                base_payload["system_instruction"] = system_prompt
            if previous_interaction_id is not None:
                base_payload["previous_interaction_id"] = previous_interaction_id
            if environment_value is not None:
                base_payload["environment"] = environment_value
            base_payload.update(self._native_request_fields(kwargs))

            client = await self._ensure_client(model=resolved_model)
            all_usage = CompletionUsage()
            all_tool_calls: List[ToolCall] = []
            current_payload = base_payload
            tools_enabled = bool(active_tools)
            for iteration in range(max_iterations + 1):
                await self._reserve_interaction_budget(current_payload, max_tokens=resolved_max_tokens)
                try:
                    interaction = await client.aio.interactions.create(timeout=timeout, **current_payload)
                except genai_errors.ContinuationInterruptedError as exc:
                    partial = getattr(exc, "partial_interaction", None)
                    partial_text, partial_reasoning, _, _, partial_usage = gemini4_io.extract_interaction_outputs(
                        partial
                    )
                    all_usage += partial_usage
                    metadata = {
                        "interaction_id": getattr(exc, "interaction_id", None),
                        "continuation_token": getattr(exc, "continuation_token", None),
                        "continuation_ids": getattr(exc, "continuation_ids", None),
                    }
                    if return_partial_on_interrupt:
                        message = self._message_from_interaction(
                            prompt=prompt,
                            model=resolved_model,
                            interaction=partial or {},
                            text=partial_text,
                            reasoning=partial_reasoning,
                            usage=all_usage,
                            tool_calls=all_tool_calls,
                            output_config=output_config,
                        )
                        message.metadata.update(metadata)
                        return self._with_turn_id(message, turn_id)
                    exc.state = {
                        **(getattr(exc, "state", None) or {}),
                        **metadata,
                        "partial_text": self._maybe_scrub(partial_text, tool_name="gemini_client"),
                        "usage": all_usage.model_dump(mode="json"),
                    }
                    self.logger.warning("Gemini continuation interrupted; resume with interaction metadata.")
                    raise

                self._raise_on_failed_status(interaction)
                text, reasoning, function_calls, _, round_usage = gemini4_io.extract_interaction_outputs(interaction)
                all_usage += round_usage
                all_usage.extra_usage["rounds"] = iteration + 1
                if background:
                    message = self._message_from_interaction(
                        prompt=prompt,
                        model=resolved_model,
                        interaction=interaction,
                        text=text,
                        reasoning=reasoning,
                        usage=all_usage,
                        tool_calls=all_tool_calls,
                        output_config=output_config,
                    )
                    return self._with_turn_id(message, turn_id)
                if not function_calls or not tools_enabled:
                    message = self._message_from_interaction(
                        prompt=prompt,
                        model=resolved_model,
                        interaction=interaction,
                        text=text,
                        reasoning=reasoning,
                        usage=all_usage,
                        tool_calls=all_tool_calls,
                        output_config=output_config,
                    )
                    if output_config is not None and message.response:
                        parsed = await self._parse_structured_output(
                            message.response,
                            output_config,
                            finish_reason=getattr(interaction, "status", None),
                            model=resolved_model,
                        )
                        message.output = parsed
                        message.data = parsed
                        message.structured_output = parsed
                    return self._with_turn_id(message, turn_id)
                if iteration >= max_iterations:
                    raise InvokeError(f"Gemini tool loop exceeded {max_iterations} iterations")

                function_results: List[Dict[str, Any]] = []
                stop_requested = False
                interaction_id = getattr(interaction, "id", None) or getattr(interaction, "interaction_id", None)
                for function_call in function_calls:
                    call_id = str(function_call.get("call_id", ""))
                    tool_name = str(function_call.get("name", ""))
                    parameters = function_call.get("arguments", {})
                    if isinstance(parameters, str):
                        parameters = json.loads(parameters)
                    if not isinstance(parameters, dict):
                        raise InvokeError(f"Gemini function call {tool_name!r} has non-object arguments")
                    tool_call = ToolCall(id=call_id, name=tool_name, arguments=parameters)
                    try:
                        result = await self._execute_tool(tool_name, parameters)
                    except HumanInteractionInterrupt as exc:
                        exc.state = {
                            **(getattr(exc, "state", None) or {}),
                            "model": resolved_model,
                            "interaction_id": interaction_id,
                            "provider_interaction_id": interaction_id,
                            "tool_call_id": call_id,
                            "tool_name": tool_name,
                        }
                        exc.tool_call_id = call_id
                        raise
                    except Exception as exc:
                        tool_call.error = str(self._maybe_scrub(str(exc), tool_name=tool_name))
                        function_results.append(
                            {
                                "type": "function_result",
                                "call_id": call_id,
                                "name": tool_name,
                                "result": self._wire_tool_result(self._maybe_scrub(str(exc), tool_name=tool_name)),
                                "is_error": True,
                            }
                        )
                    else:
                        tool_call.result = self._maybe_scrub(result, tool_name=tool_name)
                        function_results.append(
                            {
                                "type": "function_result",
                                "call_id": call_id,
                                "name": tool_name,
                                "result": self._wire_tool_result(tool_call.result),
                                "is_error": False,
                            }
                        )
                        stop_requested = stop_requested or tool_name in (stop_tools or set())
                    all_tool_calls.append(tool_call)

                current_payload = {
                    "model": resolved_model,
                    "input": function_results,
                    "previous_interaction_id": interaction_id,
                    "store": effective_store,
                    "automatic_continuation": effective_continuation,
                    "background": False,
                }
                if tools_enabled and not stop_requested:
                    current_payload["tools"] = active_tools
                if generation_config is not None:
                    current_payload["generation_config"] = generation_config
                if response_format is not None:
                    current_payload["response_format"] = response_format
                if system_prompt is not None:
                    current_payload["system_instruction"] = system_prompt
                if environment_value is not None:
                    current_payload["environment"] = environment_value
                tools_enabled = tools_enabled and not stop_requested
            raise InvokeError(f"Gemini tool loop exceeded {max_iterations} iterations")
        finally:
            self.reset_request_tools(request_tools_token)

    async def ask_stream(
        self,
        prompt: str,
        model: Optional[Union[str, Gemini4Model]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[gemini4_io.MediaInput]] = None,
        system_prompt: Optional[str] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: Optional[bool] = None,
        use_thinking: Optional[bool] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        previous_interaction_id: Optional[str] = None,
        environment: Optional[Union[str, gemini4_io.EnvironmentConfig]] = None,
        store: Optional[bool] = None,
        automatic_continuation: Optional[bool] = None,
        google_search: bool = False,
        code_execution: bool = False,
        url_context: bool = False,
        file_search_store_names: Optional[List[str]] = None,
        mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
        max_iterations: int = 15,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream text deltas via ``client.aio.interactions.create(stream=True)``.

        The producer owns the request-tool ContextVar because generator finalization can
        occur in a different task than the consumer.
        """
        del temperature, use_thinking
        turn_id = kwargs.pop("turn_id", None)
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=1)

        async def _produce() -> None:
            request_tools_token = self.bind_request_tools(tools)
            cancelled = False
            try:
                resolved_model = gemini4_io.validate_gemini4_model(
                    model if model is not None else self.model,
                    default=self._default_model,
                )
                resolved_max_tokens = self._resolve_max_tokens(max_tokens=max_tokens, model=resolved_model)
                generation_config = gemini4_io.build_generation_config(
                    model=resolved_model,
                    thinking_level=thinking_level if thinking_level is not None else self.thinking_level,
                    thinking_summaries=self.thinking_summaries,
                    max_tokens=resolved_max_tokens,
                )
                output_config = self._get_structured_config(structured_output)
                interaction_input = await self._build_interaction_input(
                    prompt,
                    history=history,
                    files=files,
                    media=media,
                )
                functions_enabled = use_tools if use_tools is not None else bool(tools) or self.enable_tools
                active_tools = self._build_tools(
                    self._resolve_function_sources(tools) if functions_enabled else (),
                    google_search=google_search if use_tools is not False else False,
                    code_execution=code_execution if use_tools is not False else False,
                    url_context=url_context if use_tools is not False else False,
                    file_search_store_names=file_search_store_names if use_tools is not False else None,
                    mcp_servers=mcp_servers if use_tools is not False else None,
                )
                effective_store = self.store if store is None else store
                effective_continuation = (
                    self.automatic_continuation if automatic_continuation is None else automatic_continuation
                )
                environment_value: Any = (
                    environment.to_wire_dict() if isinstance(environment, gemini4_io.EnvironmentConfig) else environment
                )
                base_payload: Dict[str, Any] = {
                    "model": resolved_model,
                    "input": interaction_input,
                    "store": effective_store,
                    "automatic_continuation": effective_continuation,
                    "background": False,
                }
                if active_tools:
                    base_payload["tools"] = active_tools
                if generation_config is not None:
                    base_payload["generation_config"] = generation_config
                response_format = self._build_response_format(output_config)
                if response_format is not None:
                    base_payload["response_format"] = response_format
                if system_prompt is not None:
                    base_payload["system_instruction"] = system_prompt
                if previous_interaction_id is not None:
                    base_payload["previous_interaction_id"] = previous_interaction_id
                if environment_value is not None:
                    base_payload["environment"] = environment_value
                base_payload.update(self._native_request_fields(kwargs))

                client = await self._ensure_client(model=resolved_model)
                all_usage = CompletionUsage()
                all_tool_calls: List[ToolCall] = []
                all_text: List[str] = []
                all_reasoning: List[str] = []
                pending_text = ""
                usage_interactions: set[str] = set()
                current_payload = base_payload
                tool_round = 0

                while True:
                    await self._reserve_interaction_budget(current_payload, max_tokens=resolved_max_tokens)
                    terminal_status: Optional[str] = None
                    terminal_interaction: Any = None
                    current_interaction_id: Optional[str] = current_payload.get("previous_interaction_id")
                    function_calls: Dict[str, Dict[str, Any]] = {}
                    function_order: List[str] = []
                    argument_fragments: Dict[str, List[str]] = {}
                    try:
                        sdk_stream = await client.aio.interactions.create(
                            stream=True,
                            timeout=timeout,
                            **current_payload,
                        )
                        async with self._closing_stream(sdk_stream):
                            async for event in sdk_stream:
                                parsed = gemini4_io.parse_sse_event(event)
                                event_interaction = getattr(event, "interaction", None)
                                if isinstance(event, dict):
                                    event_interaction = event.get("interaction", event_interaction)
                                if parsed.interaction_id is not None:
                                    current_interaction_id = parsed.interaction_id
                                if parsed.usage is not None and parsed.event_type == "interaction.completed":
                                    usage_key = current_interaction_id or parsed.event_id
                                    if usage_key not in usage_interactions:
                                        all_usage += parsed.usage
                                        usage_interactions.add(usage_key)
                                if parsed.text_delta:
                                    all_text.append(parsed.text_delta)
                                    pending_text += parsed.text_delta
                                    # Secret patterns span words, so a redacting client releases complete lines only.
                                    boundary = (
                                        pending_text.rfind("\n") + 1 if self.enable_redaction else len(pending_text)
                                    )
                                    if boundary:
                                        safe_text, pending_text = pending_text[:boundary], pending_text[boundary:]
                                        await queue.put(
                                            ("item", self._maybe_scrub(safe_text, tool_name="gemini_client"))
                                        )
                                if parsed.thought_delta:
                                    all_reasoning.append(parsed.thought_delta)
                                for function_call in parsed.function_calls:
                                    index = function_call.get("index")
                                    call_id = function_call.get("call_id")
                                    key = f"{current_interaction_id or ''}:{index if index is not None else call_id}"
                                    if "arguments_delta" in function_call:
                                        argument_fragments.setdefault(key, []).append(
                                            str(function_call["arguments_delta"])
                                        )
                                    else:
                                        function_calls[key] = dict(function_call)
                                        function_order.append(key)
                                if parsed.event_type == "error":
                                    raise InvokeError(parsed.error_message or "Gemini streaming interaction failed")
                                if parsed.event_type == "interaction.completed":
                                    terminal_status = parsed.status
                                    terminal_interaction = event_interaction
                                    if terminal_status != "requires_continuation":
                                        break
                    except genai_errors.ContinuationInterruptedError as exc:
                        partial = getattr(exc, "partial_interaction", None)
                        _, _, _, _, partial_usage = gemini4_io.extract_interaction_outputs(partial)
                        if getattr(partial, "id", None) not in usage_interactions:
                            all_usage += partial_usage
                        exc.state = {
                            **(getattr(exc, "state", None) or {}),
                            "interaction_id": getattr(exc, "interaction_id", None),
                            "continuation_token": getattr(exc, "continuation_token", None),
                            "continuation_ids": getattr(exc, "continuation_ids", None),
                            "partial_text": self._maybe_scrub("".join(all_text), tool_name="gemini_client"),
                            "usage": all_usage.model_dump(mode="json"),
                        }
                        self.logger.warning(
                            "Gemini streaming continuation interrupted; resume with interaction metadata."
                        )
                        raise

                    if terminal_status is None or (
                        terminal_status == "requires_continuation" and effective_continuation
                    ):
                        raise InvokeError("Gemini streaming interaction ended without a final status")
                    if terminal_status in ("failed", "cancelled"):
                        raise InvokeError(f"Gemini streaming interaction ended with status {terminal_status!r}")
                    incomplete = terminal_status == "requires_continuation"

                    completed_calls: List[Dict[str, Any]] = []
                    for key in function_order:
                        function_call = function_calls[key]
                        fragments = argument_fragments.get(key, [])
                        if fragments:
                            try:
                                function_call["arguments"] = json.loads("".join(fragments))
                            except json.JSONDecodeError as exc:
                                tool_name = function_call.get("name", "")
                                raise InvokeError(
                                    f"Gemini function call {tool_name!r} has invalid streamed JSON arguments"
                                ) from exc
                        completed_calls.append(function_call)

                    if completed_calls and active_tools and not incomplete:
                        if tool_round >= max_iterations:
                            raise InvokeError(f"Gemini tool loop exceeded {max_iterations} iterations")
                        if current_interaction_id is None:
                            raise InvokeError("Gemini tool call did not provide an interaction id")
                        tool_calls, function_results = await self._execute_interaction_tool_calls(
                            completed_calls,
                            interaction_id=current_interaction_id,
                            model=resolved_model,
                        )
                        all_tool_calls.extend(tool_calls)
                        tool_round += 1
                        current_payload = {
                            "model": resolved_model,
                            "input": function_results,
                            "previous_interaction_id": current_interaction_id,
                            "store": effective_store,
                            "automatic_continuation": effective_continuation,
                            "background": False,
                        }
                        if active_tools:
                            current_payload["tools"] = active_tools
                        if generation_config is not None:
                            current_payload["generation_config"] = generation_config
                        if response_format is not None:
                            current_payload["response_format"] = response_format
                        if system_prompt is not None:
                            current_payload["system_instruction"] = system_prompt
                        if environment_value is not None:
                            current_payload["environment"] = environment_value
                        continue

                    final_text = "".join(all_text)
                    if pending_text:
                        await queue.put(("item", self._maybe_scrub(pending_text, tool_name="gemini_client")))
                    message = self._message_from_interaction(
                        prompt=prompt,
                        model=resolved_model,
                        interaction=terminal_interaction or {},
                        text=final_text,
                        reasoning="".join(all_reasoning) or None,
                        usage=all_usage,
                        tool_calls=all_tool_calls,
                        output_config=output_config,
                    )
                    if incomplete:
                        message.metadata["continuation_token"] = getattr(
                            terminal_interaction, "continuation_token", None
                        )
                    if output_config is not None and message.response and not incomplete:
                        parsed_output = await self._parse_structured_output(
                            message.response,
                            output_config,
                            finish_reason=terminal_status,
                            model=resolved_model,
                        )
                        message.output = parsed_output
                        message.data = parsed_output
                        message.structured_output = parsed_output
                    if turn_id is not None:
                        message.turn_id = turn_id
                    await queue.put(("item", message))
                    return
            except asyncio.CancelledError:
                cancelled = True
                raise
            except BaseException as exc:
                await queue.put(("error", exc))
            finally:
                self.reset_request_tools(request_tools_token)
                if cancelled:
                    with contextlib.suppress(asyncio.QueueFull):
                        queue.put_nowait(("done", None))
                else:
                    await queue.put(("done", None))

        producer = asyncio.create_task(_produce())
        try:
            while True:
                kind, value = await queue.get()
                if kind == "item":
                    yield value
                elif kind == "error":
                    raise value
                else:
                    return
        finally:
            if not producer.done():
                producer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await producer

    async def invoke(
        self,
        prompt: str,
        *,
        output_type: Optional[type] = None,
        structured_output: Optional[StructuredOutputConfig] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        system_prompt: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[gemini4_io.MediaInput]] = None,
        use_tools: bool = False,
        tools: Optional[list] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> InvokeResult:
        """Stateless Gemini 4 invocation via ``client.aio.interactions.create(store=False)``."""
        del temperature
        requested_model = model.value if isinstance(model, Gemini4Model) else model
        resolved_model = gemini4_io.validate_gemini4_model(
            self._resolve_invoke_model(requested_model),
            default=self._default_model,
        )
        request_tools_token = self.bind_request_tools(tools if use_tools else None)
        try:
            resolved_max_tokens = self._resolve_invoke_max_tokens(max_tokens=max_tokens, model=resolved_model)
            output_config = self._build_invoke_structured_config(output_type, structured_output)
            effective_thinking_level = thinking_level if thinking_level is not None else self.thinking_level
            if output_config is not None and effective_thinking_level is None:
                effective_thinking_level = "low"
            generation_config = gemini4_io.build_generation_config(
                model=resolved_model,
                thinking_level=effective_thinking_level,
                thinking_summaries=self.thinking_summaries,
                max_tokens=resolved_max_tokens,
            )
            response_format = self._build_response_format(output_config)
            interaction_input = await self._build_interaction_input(
                prompt,
                history=None,
                files=files,
                media=media,
            )
            active_tools = self._build_tools(
                self._resolve_function_sources(tools) if use_tools else (),
                google_search=False,
                code_execution=False,
                url_context=False,
                file_search_store_names=None,
                mcp_servers=None,
            )
            base_payload: Dict[str, Any] = {
                "model": resolved_model,
                "input": interaction_input,
                "store": False,
                "automatic_continuation": self.automatic_continuation,
                "background": False,
            }
            if active_tools:
                base_payload["tools"] = active_tools
            if generation_config is not None:
                base_payload["generation_config"] = generation_config
            if response_format is not None:
                base_payload["response_format"] = response_format
            if system_prompt is not None:
                base_payload["system_instruction"] = system_prompt

            client = await self._ensure_client(model=resolved_model)
            usage = CompletionUsage()
            replay_input = self._replay_input(interaction_input)
            current_payload = dict(base_payload)
            for tool_round in range(self._invoke_max_tool_rounds + 1):
                await self._reserve_interaction_budget(current_payload, max_tokens=resolved_max_tokens)
                interaction = await client.aio.interactions.create(timeout=timeout, **current_payload)
                self._raise_on_failed_status(interaction)
                text, _, function_calls, _, round_usage = gemini4_io.extract_interaction_outputs(interaction)
                usage += round_usage
                usage.extra_usage["rounds"] = tool_round + 1
                if not function_calls or not active_tools:
                    scrubbed_text = self._maybe_scrub(text, tool_name="gemini_client")
                    output: Any = scrubbed_text
                    if output_config is not None:
                        output = await self._parse_structured_output(
                            scrubbed_text,
                            output_config,
                            finish_reason=getattr(interaction, "status", None),
                            model=resolved_model,
                        )
                    return self._build_invoke_result(
                        output=output,
                        output_type=output_config.output_type if output_config is not None else None,
                        model=resolved_model,
                        usage=usage,
                        raw_response=interaction,
                    )
                if tool_round >= self._invoke_max_tool_rounds:
                    raise InvokeError(f"Gemini invoke tool loop exceeded {self._invoke_max_tool_rounds} iterations")

                interaction_id = getattr(interaction, "id", None) or getattr(interaction, "interaction_id", None)
                _, function_results = await self._execute_interaction_tool_calls(
                    function_calls,
                    interaction_id=interaction_id,
                    model=resolved_model,
                )
                replay_input.extend(self._interaction_steps_for_replay(interaction))
                replay_input.extend(function_results)
                current_payload = dict(base_payload)
                current_payload["input"] = replay_input
                current_payload["tools"] = active_tools
            raise InvokeError(f"Gemini invoke tool loop exceeded {self._invoke_max_tool_rounds} iterations")
        except (HumanInteractionInterrupt, InvokeError):
            raise
        except Exception as exc:
            raise self._handle_invoke_error(exc) from exc
        finally:
            self.reset_request_tools(request_tools_token)

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> AIMessage:
        """Resume a HITL-suspended interaction via ``previous_interaction_id``."""
        interaction_id = state.get("interaction_id") or state.get("provider_interaction_id")
        tool_call_id = state.get("tool_call_id")
        if not interaction_id:
            raise ValueError("Missing interaction_id in Gemini resume state")
        if not tool_call_id:
            raise ValueError("Missing tool_call_id in Gemini resume state")

        state_model = state.get("model")
        resolved_model = gemini4_io.validate_gemini4_model(
            state_model if state_model is not None else self.model,
            default=self._default_model,
        )
        resolved_max_tokens = self._resolve_max_tokens(model=resolved_model)
        generation_config = gemini4_io.build_generation_config(
            model=resolved_model,
            thinking_level=self.thinking_level,
            thinking_summaries=self.thinking_summaries,
            max_tokens=resolved_max_tokens,
        )
        request_tools_token = self.bind_request_tools(None)
        try:
            active_tools = self._build_tools(
                self._resolve_function_sources(None) if self.enable_tools else (),
                google_search=False,
                code_execution=False,
                url_context=False,
                file_search_store_names=None,
                mcp_servers=None,
            )
            current_payload: Dict[str, Any] = {
                "model": resolved_model,
                "input": [
                    {
                        "type": "function_result",
                        "call_id": str(tool_call_id),
                        "name": str(state.get("tool_name") or "handoff_to_human"),
                        "result": self._wire_tool_result(self._maybe_scrub(user_input, tool_name="human_input")),
                        "is_error": False,
                    }
                ],
                "previous_interaction_id": str(interaction_id),
                "store": True,
                "automatic_continuation": self.automatic_continuation,
                "background": False,
            }
            if active_tools:
                current_payload["tools"] = active_tools
            if generation_config is not None:
                current_payload["generation_config"] = generation_config

            client = await self._ensure_client(model=resolved_model)
            usage = CompletionUsage()
            all_tool_calls: List[ToolCall] = []
            for tool_round in range(self._invoke_max_tool_rounds + 1):
                await self._reserve_interaction_budget(current_payload, max_tokens=resolved_max_tokens)
                interaction = await client.aio.interactions.create(**current_payload)
                self._raise_on_failed_status(interaction)
                text, reasoning, function_calls, _, round_usage = gemini4_io.extract_interaction_outputs(interaction)
                usage += round_usage
                usage.extra_usage["rounds"] = tool_round + 1
                if not function_calls or not active_tools:
                    return self._message_from_interaction(
                        prompt=user_input,
                        model=resolved_model,
                        interaction=interaction,
                        text=text,
                        reasoning=reasoning,
                        usage=usage,
                        tool_calls=all_tool_calls,
                        output_config=None,
                    )
                if tool_round >= self._invoke_max_tool_rounds:
                    raise InvokeError(f"Gemini resume tool loop exceeded {self._invoke_max_tool_rounds} iterations")

                next_interaction_id = getattr(interaction, "id", None) or getattr(interaction, "interaction_id", None)
                tool_calls, function_results = await self._execute_interaction_tool_calls(
                    function_calls,
                    interaction_id=next_interaction_id,
                    model=resolved_model,
                    tool_context={"session_id": session_id},
                )
                all_tool_calls.extend(tool_calls)
                current_payload = {
                    "model": resolved_model,
                    "input": function_results,
                    "previous_interaction_id": next_interaction_id,
                    "store": True,
                    "automatic_continuation": self.automatic_continuation,
                    "background": False,
                }
                if active_tools:
                    current_payload["tools"] = active_tools
                if generation_config is not None:
                    current_payload["generation_config"] = generation_config
            raise InvokeError(f"Gemini resume tool loop exceeded {self._invoke_max_tool_rounds} iterations")
        finally:
            self.reset_request_tools(request_tools_token)

    async def get_interaction(
        self, interaction_id: str, *, include_input: bool = False
    ) -> gemini4_io.InteractionHandle:
        """Fetch current status/output of an interaction via ``client.aio.interactions.get``."""
        client = await self._ensure_client()
        interaction = await client.aio.interactions.get(interaction_id, include_input=include_input)
        return gemini4_io.interaction_to_handle(interaction)

    async def wait_for_interaction(
        self, interaction_id: str, *, poll_interval: float = 2.0, timeout: float = 600.0
    ) -> AIMessage:
        """Poll a background interaction asynchronously until terminal status or timeout."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout

        async def await_before_deadline(operation: Any) -> Any:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError(f"Gemini interaction {interaction_id!r} did not finish before the timeout")
            try:
                return await asyncio.wait_for(operation(), timeout=remaining)
            except asyncio.TimeoutError as exc:
                raise TimeoutError(f"Gemini interaction {interaction_id!r} did not finish before the timeout") from exc

        client = await await_before_deadline(lambda: self._ensure_client())
        terminal_statuses = {"completed", "requires_action", "incomplete", "budget_exceeded"}
        while True:
            interaction = await await_before_deadline(
                lambda: client.aio.interactions.get(interaction_id, include_input=False)
            )
            handle = gemini4_io.interaction_to_handle(interaction)
            if handle.status in {"failed", "cancelled"}:
                raise RuntimeError(f"Gemini interaction {interaction_id!r} ended with status {handle.status!r}")
            if handle.status in terminal_statuses:
                text, reasoning, _, _, usage = gemini4_io.extract_interaction_outputs(interaction)
                message = self._message_from_interaction(
                    prompt="",
                    model=handle.model or self.model,
                    interaction=interaction,
                    text=text,
                    reasoning=reasoning,
                    usage=usage,
                    tool_calls=[],
                    output_config=None,
                )
                message.metadata.update(
                    {
                        "interaction_id": handle.id or interaction_id,
                        "status": handle.status,
                        "environment_id": handle.environment_id,
                        "continuation_token": handle.continuation_token,
                        "continuation_ids": handle.continuation_ids,
                    }
                )
                message.finish_reason = handle.status
                return message

            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError(f"Gemini interaction {interaction_id!r} did not finish before the timeout")
            await asyncio.sleep(min(poll_interval, remaining))

    async def cancel_interaction(self, interaction_id: str) -> gemini4_io.InteractionHandle:
        """Cancel an in-progress interaction via ``client.aio.interactions.cancel``."""
        client = await self._ensure_client()
        interaction = await client.aio.interactions.cancel(interaction_id)
        return gemini4_io.interaction_to_handle(interaction)

    async def delete_interaction(self, interaction_id: str) -> None:
        """Delete a stored interaction via ``client.aio.interactions.delete``."""
        client = await self._ensure_client()
        await client.aio.interactions.delete(interaction_id)

    @staticmethod
    def _managed_agent_value(agent: Union[str, ManagedAgent]) -> str:
        """Return the provider identifier for a managed-agent selector."""
        return agent.value if isinstance(agent, ManagedAgent) else str(agent)

    def _build_managed_agent_config(
        self,
        agent: Union[str, ManagedAgent],
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]],
        model: Optional[Union[str, Gemini4Model]],
        max_total_tokens: Optional[int],
    ) -> tuple[str, Dict[str, Any], str]:
        """Normalize the managed-agent selector and public wire configuration."""
        resolved_agent = self._managed_agent_value(agent)
        if isinstance(agent_config, ManagedAgentConfig):
            config_agent = self._managed_agent_value(agent_config.agent)
            if resolved_agent == ManagedAgent.ANTIGRAVITY.value and config_agent != resolved_agent:
                resolved_agent = config_agent
            wire_config = agent_config.to_agent_config_dict()
        else:
            wire_config = dict(agent_config or {})
            config_agent = wire_config.pop("agent", None)
            if config_agent is not None and resolved_agent == ManagedAgent.ANTIGRAVITY.value:
                resolved_agent = self._managed_agent_value(config_agent)
            agent_type = wire_config.pop("agent_type", None)
            if agent_type is not None:
                wire_config.setdefault("type", agent_type)

        if "type" not in wire_config:
            if "antigravity" in resolved_agent:
                wire_config["type"] = "antigravity"
            elif "deep-research" in resolved_agent:
                wire_config["type"] = "deep-research"
            else:
                wire_config["type"] = "dynamic"

        configured_model = wire_config.get("model")
        if configured_model is not None:
            wire_config["model"] = gemini4_io.validate_gemini4_model(
                configured_model,
                default=self._default_model,
            )
        if model is not None:
            wire_config["model"] = gemini4_io.validate_gemini4_model(model, default=self._default_model)
        if max_total_tokens is not None:
            wire_config["max_total_tokens"] = max_total_tokens

        client_model = wire_config.get("model")
        resolved_client_model = gemini4_io.validate_gemini4_model(
            client_model if client_model is not None else self.model,
            default=self._default_model,
        )
        return resolved_agent, wire_config, resolved_client_model

    @staticmethod
    def _build_managed_environment(
        environment: Optional[Union[str, EnvironmentConfig]],
        environment_id: Optional[str],
    ) -> tuple[Optional[Union[str, Dict[str, Any]]], Optional[str]]:
        """Merge an optional persistent environment id into the managed-agent environment."""
        if isinstance(environment, EnvironmentConfig):
            wire_environment: Optional[Union[str, Dict[str, Any]]] = environment.to_wire_dict()
        elif environment is None and environment_id is not None:
            wire_environment = {"type": "remote"}
        else:
            wire_environment = environment

        if environment_id is not None:
            if isinstance(wire_environment, str):
                wire_environment = {"type": wire_environment}
            if wire_environment is None:
                wire_environment = {"type": "remote"}
            wire_environment["environment_id"] = environment_id

        resolved_environment_id = environment_id
        if resolved_environment_id is None and isinstance(wire_environment, dict):
            value = wire_environment.get("environment_id")
            resolved_environment_id = str(value) if value is not None else None
        return wire_environment, resolved_environment_id

    async def _build_managed_agent_payload(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent],
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]],
        model: Optional[Union[str, Gemini4Model]],
        environment: Optional[Union[str, EnvironmentConfig]],
        environment_id: Optional[str],
        previous_interaction_id: Optional[str],
        system_instruction: Optional[str],
        files: Optional[List[Union[str, Path]]],
        media: Optional[Sequence[MediaInput]],
        tools: Optional[List[Dict[str, Any]]],
        background: bool,
        max_total_tokens: Optional[int],
    ) -> tuple[Dict[str, Any], str, str, Optional[str]]:
        """Build a managed-agent request without adding a conflicting top-level model."""
        resolved_agent, wire_config, resolved_model = self._build_managed_agent_config(
            agent,
            agent_config,
            model,
            max_total_tokens,
        )
        wire_environment, resolved_environment_id = self._build_managed_environment(environment, environment_id)
        interaction_input = await self._build_interaction_input(
            prompt,
            history=None,
            files=files,
            media=media,
        )
        active_tools = self._build_tools(
            self._resolve_function_sources(tools) if tools or self.enable_tools else (),
            google_search=False,
            code_execution=False,
            url_context=False,
            file_search_store_names=None,
            mcp_servers=None,
        )
        payload: Dict[str, Any] = {
            "agent": resolved_agent,
            "agent_config": wire_config,
            "input": interaction_input,
            "store": True if background else self.store,
            # The SDK rejects a disabled continuation on background requests.
            "automatic_continuation": True if background else self.automatic_continuation,
            "background": background,
        }
        if wire_environment is not None:
            payload["environment"] = wire_environment
        if previous_interaction_id is not None:
            payload["previous_interaction_id"] = previous_interaction_id
        if system_instruction is not None:
            payload["system_instruction"] = system_instruction
        if active_tools:
            payload["tools"] = active_tools
        return payload, resolved_agent, resolved_model, resolved_environment_id

    def _managed_agent_message(
        self,
        *,
        prompt: str,
        model: str,
        agent: str,
        environment_id: Optional[str],
        interaction: Any,
        text: str,
        reasoning: Optional[str],
        usage: CompletionUsage,
    ) -> AIMessage:
        """Normalize a managed-agent response and preserve sandbox continuity metadata."""
        message = self._message_from_interaction(
            prompt=prompt,
            model=model,
            interaction=interaction,
            text=text,
            reasoning=reasoning,
            usage=usage,
            tool_calls=[],
            output_config=None,
        )
        handle = gemini4_io.interaction_to_handle(interaction)
        message.metadata.update(
            {
                "interaction_id": handle.id or message.metadata.get("interaction_id"),
                "status": handle.status or message.metadata.get("status"),
                "agent": handle.agent or agent,
                "environment_id": handle.environment_id or environment_id,
            }
        )
        return message

    async def run_managed_agent(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        background: bool = False,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AIMessage:
        """Invoke a Google Managed Agent (Antigravity / Deep Research) asynchronously."""
        request_tools_token = self.bind_request_tools(tools)
        try:
            payload, resolved_agent, resolved_model, resolved_environment_id = await self._build_managed_agent_payload(
                prompt,
                agent=agent,
                agent_config=agent_config,
                model=model,
                environment=environment,
                environment_id=environment_id,
                previous_interaction_id=previous_interaction_id,
                system_instruction=system_instruction,
                files=files,
                media=media,
                tools=tools,
                background=background,
                max_total_tokens=max_total_tokens,
            )
            await self._reserve_interaction_budget(payload, max_tokens=max_total_tokens)
            client = await self._ensure_client(model=resolved_model)
            try:
                interaction = await client.aio.interactions.create(timeout=timeout, **payload)
            except genai_errors.ContinuationInterruptedError as exc:
                partial = getattr(exc, "partial_interaction", None)
                partial_text, _, _, _, partial_usage = gemini4_io.extract_interaction_outputs(partial)
                exc.state = {
                    **(getattr(exc, "state", None) or {}),
                    "interaction_id": getattr(exc, "interaction_id", None),
                    "continuation_token": getattr(exc, "continuation_token", None),
                    "continuation_ids": getattr(exc, "continuation_ids", None),
                    "partial_text": self._maybe_scrub(partial_text, tool_name="gemini_client"),
                    "usage": partial_usage.model_dump(mode="json"),
                }
                self.logger.warning("Gemini managed-agent continuation interrupted; resume with interaction metadata.")
                raise

            self._raise_on_failed_status(interaction)
            text, reasoning, _, _, usage = gemini4_io.extract_interaction_outputs(interaction)
            return self._managed_agent_message(
                prompt=prompt,
                model=resolved_model,
                agent=resolved_agent,
                environment_id=resolved_environment_id,
                interaction=interaction,
                text=text,
                reasoning=reasoning,
                usage=usage,
            )
        finally:
            self.reset_request_tools(request_tools_token)

    async def stream_managed_agent(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream text deltas and terminal ``AIMessage`` from a Google Managed Agent."""
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=1)

        async def _produce() -> None:
            request_tools_token = self.bind_request_tools(tools)
            cancelled = False
            try:
                payload, resolved_agent, resolved_model, resolved_environment_id = (
                    await self._build_managed_agent_payload(
                        prompt,
                        agent=agent,
                        agent_config=agent_config,
                        model=model,
                        environment=environment,
                        environment_id=environment_id,
                        previous_interaction_id=previous_interaction_id,
                        system_instruction=system_instruction,
                        files=files,
                        media=media,
                        tools=tools,
                        background=False,
                        max_total_tokens=max_total_tokens,
                    )
                )
                payload["stream"] = True
                await self._reserve_interaction_budget(payload, max_tokens=max_total_tokens)
                client = await self._ensure_client(model=resolved_model)
                all_text: List[str] = []
                all_reasoning: List[str] = []
                all_usage = CompletionUsage()
                pending_text = ""
                usage_interactions: set[str] = set()
                terminal_interaction: Any = None
                terminal_status: Optional[str] = None
                try:
                    sdk_stream = await client.aio.interactions.create(timeout=timeout, **payload)
                    async with self._closing_stream(sdk_stream):
                        async for event in sdk_stream:
                            parsed = gemini4_io.parse_sse_event(event)
                            event_interaction = getattr(event, "interaction", None)
                            if isinstance(event, dict):
                                event_interaction = event.get("interaction", event_interaction)
                            if parsed.usage is not None and parsed.event_type == "interaction.completed":
                                usage_key = parsed.interaction_id or parsed.event_id
                                if usage_key not in usage_interactions:
                                    all_usage += parsed.usage
                                    usage_interactions.add(usage_key)
                            if parsed.text_delta:
                                all_text.append(parsed.text_delta)
                                pending_text += parsed.text_delta
                                boundary = pending_text.rfind("\n") + 1 if self.enable_redaction else len(pending_text)
                                if boundary:
                                    safe_text, pending_text = pending_text[:boundary], pending_text[boundary:]
                                    await queue.put(("item", self._maybe_scrub(safe_text, tool_name="gemini_client")))
                            if parsed.thought_delta:
                                all_reasoning.append(parsed.thought_delta)
                            if parsed.event_type == "error":
                                raise InvokeError(parsed.error_message or "Gemini managed-agent stream failed")
                            if parsed.event_type == "interaction.completed":
                                terminal_status = parsed.status
                                terminal_interaction = event_interaction
                                if terminal_status != "requires_continuation":
                                    break
                except genai_errors.ContinuationInterruptedError as exc:
                    exc.state = {
                        **(getattr(exc, "state", None) or {}),
                        "interaction_id": getattr(exc, "interaction_id", None),
                        "continuation_token": getattr(exc, "continuation_token", None),
                        "continuation_ids": getattr(exc, "continuation_ids", None),
                        "partial_text": self._maybe_scrub("".join(all_text), tool_name="gemini_client"),
                        "usage": all_usage.model_dump(mode="json"),
                    }
                    self.logger.warning(
                        "Gemini managed-agent stream continuation interrupted; resume with interaction metadata."
                    )
                    raise

                if terminal_status is None or terminal_status == "requires_continuation":
                    raise InvokeError("Gemini managed-agent stream ended without a final status")
                if terminal_status == "failed":
                    raise InvokeError("Gemini managed-agent stream failed")
                if pending_text:
                    await queue.put(("item", self._maybe_scrub(pending_text, tool_name="gemini_client")))
                message = self._managed_agent_message(
                    prompt=prompt,
                    model=resolved_model,
                    agent=resolved_agent,
                    environment_id=resolved_environment_id,
                    interaction=terminal_interaction or {},
                    text="".join(all_text),
                    reasoning="".join(all_reasoning) or None,
                    usage=all_usage,
                )
                await queue.put(("item", message))
            except asyncio.CancelledError:
                cancelled = True
                raise
            except BaseException as exc:
                await queue.put(("error", exc))
            finally:
                self.reset_request_tools(request_tools_token)
                if cancelled:
                    with contextlib.suppress(asyncio.QueueFull):
                        queue.put_nowait(("done", None))
                else:
                    await queue.put(("done", None))

        producer = asyncio.create_task(_produce())
        try:
            while True:
                kind, value = await queue.get()
                if kind == "item":
                    yield value
                elif kind == "error":
                    raise value
                else:
                    return
        finally:
            if not producer.done():
                producer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await producer

    async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]:
        """Provision a remote sandbox environment via ``client.aio.environments.create``."""
        # The create request is not the Interactions ``Environment`` shape: it takes no ``type``/``env``.
        payload = config.to_wire_dict()
        payload.pop("type", None)
        if config.env:
            raise ValueError("env is not supported by environments.create")
        payload.pop("env", None)
        if not payload.get("sources"):
            payload.pop("sources", None)
        environment_id = payload.pop("environment_id", None)
        if environment_id is not None:
            if config.sources:
                raise ValueError("sources cannot be combined with environment_id when forking an environment")
            payload["from_environment"] = self._validate_environment_id(environment_id)
        client = await self._ensure_client()
        environment = await client.aio.environments.create(**payload)
        plain_environment = self._plain_response_value(environment)
        return plain_environment if isinstance(plain_environment, dict) else {"value": plain_environment}

    async def upload_environment_file(
        self,
        environment_id: str,
        remote_path: str,
        file: Union[str, Path, bytes],
        *,
        mime_type: Optional[str] = None,
        overwrite: bool = True,
    ) -> Dict[str, Any]:
        """Upload a file into a remote sandbox via ``client.aio.environments.files.upload``."""
        self._validate_environment_id(environment_id)
        self._validate_remote_path(remote_path)
        upload_file: Union[bytes, Path]
        if isinstance(file, bytes):
            upload_file = file
        else:
            local_path = Path(file)
            upload_file = await asyncio.to_thread(local_path.read_bytes)
            if mime_type is None:
                mime_type, _ = mimetypes.guess_type(local_path.name)

        client = await self._ensure_client()
        uploaded = await client.aio.environments.files.upload(
            path=remote_path,
            file=upload_file,
            environment_id=environment_id,
            mime_type=mime_type,
            overwrite=overwrite,
        )
        plain_upload = self._plain_response_value(uploaded)
        return plain_upload if isinstance(plain_upload, dict) else {"value": plain_upload}

    async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes:
        """Download a file from a remote sandbox via ``client.aio.environments.files.download``."""
        self._validate_environment_id(environment_id)
        self._validate_remote_path(remote_path)
        client = await self._ensure_client()
        return await client.aio.environments.files.download(path=remote_path, environment_id=environment_id)

    async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]:
        """List files in a remote sandbox via ``client.aio.environments.files.list``."""
        self._validate_environment_id(environment_id)
        client = await self._ensure_client()
        files = await client.aio.environments.files.list(environment=environment_id, path="")
        return self._plain_file_list(files)

    async def delete_environment(self, environment_id: str) -> None:
        """Delete a remote sandbox via ``client.aio.environments.delete``."""
        self._validate_environment_id(environment_id)
        client = await self._ensure_client()
        await client.aio.environments.delete(environment_id)
