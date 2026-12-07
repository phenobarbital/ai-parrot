"""Gemini 4 native asynchronous Interactions client."""

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Literal, NoReturn, Optional, Sequence, Union

from google.genai import errors as genai_errors

from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError, TruncatedResponseError
from parrot.memory.render import HistoryMessage
from parrot.models import AIMessage, CompletionUsage, StructuredOutputConfig, ToolCall
from parrot.models.responses import InvokeResult

from . import gemini4_io
from .client import GoogleGenAIClient
from .gemini4_agents import Gemini4AgentsMixin
from .gemini4_io import EnvironmentConfig, InteractionHandle, MediaInput
from .gemini4_runtime import Gemini4RuntimeMixin
from .models import Gemini4Model

#: Request fields a raw ``extra_body`` may not replace.
_PROTECTED_BODY_FIELDS = frozenset(
    {"agent_config", "agentConfig", "generation_config", "generationConfig", "model", "temperature", "thinking_budget"}
)
#: ``generation_config`` keys a caller may override on a Gemini 4 request.
_GENERATION_OVERRIDES = frozenset(
    {"max_output_tokens", "seed", "stop_sequences", "thinking_level", "thinking_summaries", "tool_choice", "top_p"}
)
#: Inherited ``generate_content`` / batch features that bypass the Gemini 4 rules, events and budget.
_LEGACY_ASYNC_METHODS = (
    "ask_batch",
    "generate_music_clip",
    "batch_ask",
    "ask_to_image",
    "cancel_batch_job",
    "create_conversation_script",
    "create_speech",
    "deep_research",
    "detect_objects",
    "document_understanding",
    "download_and_parse_batch_results",
    "generate_image",
    "generate_image_batch",
    "generate_images",
    "generate_music_batch",
    "generate_speech",
    "generate_video_batch",
    "generate_video_clip",
    "generate_video_reel",
    "generate_videos",
    "get_batch_job",
    "image_identification",
    "image_understanding",
    "list_batch_jobs",
    "persist_batch_results",
    "question",
    "transcribe_audio",
    "video_generation",
    "video_understanding",
)
_LEGACY_STREAM_METHODS = ("generate_music", "generate_music_stream")
_LEGACY_SYNC_METHODS = (
    "analyze_product_review",
    "analyze_sentiment",
    "extract_key_points",
    "summarize_text",
    "translate_text",
)


class GeminiClient(Gemini4RuntimeMixin, Gemini4AgentsMixin, GoogleGenAIClient):
    """Gemini 4 native asynchronous Interactions client.

    Serves ``ask``, ``ask_stream``, ``invoke``, ``resume``, background interactions, Google Managed
    Agents and their remote sandbox environments for the active Gemini 4 models only. Legacy
    ``generate_content`` features remain on :class:`GoogleGenAIClient`.
    """

    client_type: str = "gemini"
    client_name: str = "gemini"
    provider_keys: tuple[str, ...] = ("gemini",)
    models: type[Gemini4Model] = Gemini4Model
    _default_model: str = Gemini4Model.GEMINI_4_NEON.value
    _fallback_model: str = Gemini4Model.GEMINI_4_HYDROGEN.value
    _lightweight_model: str = Gemini4Model.GEMINI_4_HYDROGEN.value
    supports_enforced_request_tools: bool = True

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

        Raises:
            ValueError: For a non-Gemini-4 model or a Vertex AI configuration.
        """
        if kwargs.get("vertexai") or kwargs.get("model_garden"):
            raise ValueError("GeminiClient does not support Vertex AI; use GoogleGenAIClient")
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
        #: Background interactions whose usage has already been reported, oldest first.
        self._reported_interactions: Dict[str, None] = {}

    def _resolve_invoke_model(self, model: Optional[str] = None) -> str:
        """Prefer the lightweight model unless a model was selected explicitly."""
        if model is None and not self._explicit_model:
            return self._lightweight_model
        return super()._resolve_invoke_model(model)

    def _generation_config(
        self, model: str, thinking_level: Optional[Union[str, Any]], max_tokens: Optional[int]
    ) -> Optional[Dict[str, Any]]:
        """Build the generation configuration using the client-level defaults."""
        return gemini4_io.build_generation_config(
            model=model,
            thinking_level=thinking_level if thinking_level is not None else self.thinking_level,
            thinking_summaries=self.thinking_summaries,
            max_tokens=max_tokens,
        )

    @staticmethod
    def _validate_overrides(model: str, overrides: Any) -> Dict[str, Any]:
        """Check caller ``generation_config`` overrides against the Gemini 4 rules.

        Raises:
            ValueError: For a non-mapping, an unsupported key or an unsupported thinking level.
        """
        if not isinstance(overrides, dict):
            raise ValueError("generation_config must be a dict")
        unsupported = sorted(set(overrides) - _GENERATION_OVERRIDES)
        if unsupported:
            raise ValueError(f"Unsupported Gemini 4 generation_config keys: {', '.join(unsupported)}")
        checked = {key: value for key, value in overrides.items() if value is not None}
        if checked.get("thinking_level") is not None:
            level = gemini4_io.build_generation_config(model=model, thinking_level=checked["thinking_level"])
            checked.update(level or {})
        return checked

    @staticmethod
    def _validate_extra_body(extra_body: Any) -> None:
        """Refuse a raw body override that would replace a validated Gemini 4 field.

        Raises:
            ValueError: For a non-mapping, or a body naming a protected field.
        """
        if extra_body is None:
            return
        if not isinstance(extra_body, dict):
            raise ValueError("extra_body must be a dict")
        protected = sorted(set(extra_body) & _PROTECTED_BODY_FIELDS)
        if protected:
            raise ValueError(f"extra_body cannot override: {', '.join(protected)}")

    async def _prepare_request(
        self,
        prompt: str,
        *,
        model: Optional[Union[str, Gemini4Model]],
        max_tokens: Optional[int],
        files: Optional[List[Union[str, Path]]],
        media: Optional[Sequence[MediaInput]],
        system_prompt: Optional[str],
        structured_output: Union[type, StructuredOutputConfig, None],
        history: Optional[Sequence[HistoryMessage]],
        tools: Optional[List[Dict[str, Any]]],
        use_tools: Optional[bool],
        thinking_level: Optional[Union[str, Any]],
        previous_interaction_id: Optional[str],
        environment: Optional[Union[str, EnvironmentConfig]],
        background: bool,
        store: Optional[bool],
        automatic_continuation: Optional[bool],
        continuation_token: Optional[str],
        builtin_tools: Dict[str, Any],
        extra: Dict[str, Any],
    ) -> tuple[Dict[str, Any], Optional[StructuredOutputConfig], int]:
        """Build the first request shared by ``ask`` and ``ask_stream``.

        Returns:
            The request payload, the structured-output configuration and the output-token ceiling.
        """
        resolved_model = gemini4_io.validate_gemini4_model(
            model if model is not None else self.model, default=self._default_model
        )
        resolved_max_tokens = self._resolve_max_tokens(max_tokens=max_tokens, model=resolved_model)
        generation_config = self._generation_config(resolved_model, thinking_level, resolved_max_tokens)
        output_config = self._get_structured_config(structured_output)
        interaction_input = await self._build_interaction_input(prompt, history=history, files=files, media=media)
        functions_enabled = use_tools if use_tools is not None else bool(tools) or self.enable_tools
        active_tools = self._build_tools(
            self._resolve_function_sources(tools) if functions_enabled else (),
            **(builtin_tools if use_tools is not False else {}),
        )
        payload = self._request_payload(
            model=resolved_model,
            interaction_input=interaction_input,
            store=True if background else self.store if store is None else store,
            continuation=self._effective_continuation(automatic_continuation, background),
            background=background,
            tools=active_tools,
            generation_config=generation_config,
            response_format=self._build_response_format(output_config),
            system_prompt=system_prompt,
            previous_interaction_id=previous_interaction_id,
            environment=environment.to_wire_dict() if isinstance(environment, EnvironmentConfig) else environment,
        )
        extra = dict(extra)
        self._validate_extra_body(extra.get("extra_body"))
        overrides = extra.pop("generation_config", None)
        if overrides is not None:
            payload["generation_config"] = {
                **(payload.get("generation_config") or {}),
                **self._validate_overrides(resolved_model, overrides),
            }
        payload.update(self._native_request_fields(extra))
        self._apply_continuation(payload, continuation_token)
        return payload, output_config, resolved_max_tokens

    async def ask(
        self,
        prompt: str,
        model: Optional[Union[str, Gemini4Model]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        system_prompt: Optional[str] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: Optional[bool] = None,
        use_thinking: Optional[bool] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        previous_interaction_id: Optional[str] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = None,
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
        continuation_token: Optional[str] = None,
        continuation_steps: Optional[Sequence[Any]] = None,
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
            continuation_token: Token of a ``requires_continuation`` result to resume. A stored interaction
                also needs ``previous_interaction_id``; an unstored one needs the original input again.
            continuation_steps: Earlier partial steps produced before ``continuation_token`` (for example,
                ``metadata['continuation_steps']``), preserved in stateless follow-up replays if the resumed
                turn triggers tool calls.
            **kwargs: Additional supported native request fields.

        Raises:
            InvokeError: If the interaction fails, is cancelled or exhausts the provider budget.
            TruncatedResponseError: If structured output was requested and the response is incomplete.
        """
        del temperature, use_thinking
        turn_id = kwargs.pop("turn_id", None)
        prior_steps = self._normalize_continuation_steps(continuation_steps, continuation_token=continuation_token)
        token = self.bind_request_tools(tools)
        try:
            payload, output_config, resolved_max_tokens = await self._prepare_request(
                prompt,
                model=model,
                max_tokens=max_tokens,
                files=files,
                media=media,
                system_prompt=system_prompt,
                structured_output=structured_output,
                history=history,
                tools=tools,
                use_tools=use_tools,
                thinking_level=thinking_level,
                previous_interaction_id=previous_interaction_id,
                environment=environment,
                background=background,
                store=store,
                automatic_continuation=automatic_continuation,
                continuation_token=continuation_token,
                builtin_tools={
                    "google_search": google_search,
                    "code_execution": code_execution,
                    "url_context": url_context,
                    "file_search_store_names": file_search_store_names,
                    "mcp_servers": mcp_servers,
                },
                extra=kwargs,
            )
            async with self._lifecycle(
                payload["model"], system_prompt=system_prompt, has_tools="tools" in payload
            ) as call:
                client = await self._ensure_client(model=payload["model"])
                try:
                    interaction, text, reasoning = await self._run_rounds(
                        call,
                        client,
                        payload,
                        max_tokens=resolved_max_tokens,
                        timeout=timeout,
                        max_rounds=max_iterations,
                        label="tool loop",
                        stop_tools=stop_tools,
                        continuation_steps=prior_steps,
                    )
                    metadata: Dict[str, Any] = {}
                except genai_errors.ContinuationInterruptedError as exc:
                    if not return_partial_on_interrupt:
                        raise
                    interaction = call.partial or {}
                    text, reasoning, _, _, _ = gemini4_io.extract_interaction_outputs(call.partial)
                    metadata = {
                        "interaction_id": getattr(exc, "interaction_id", None),
                        "continuation_token": getattr(exc, "continuation_token", None),
                        "continuation_ids": getattr(exc, "continuation_ids", None),
                        "truncated": True,
                        "status": "requires_continuation",
                    }
                    if call.continuation_steps:
                        metadata["continuation_steps"] = (
                            [self._scrub_step(step) for step in call.continuation_steps]
                            if self.enable_redaction
                            else list(call.continuation_steps)
                        )
                    call.finish_reason = "requires_continuation"
                call.message = self._message_from_interaction(
                    prompt=prompt,
                    model=call.model,
                    interaction=interaction,
                    text=text,
                    reasoning=reasoning,
                    usage=call.usage,
                    tool_calls=call.tool_calls,
                    output_config=output_config,
                    media=call.media or None,
                    continuation_steps=call.continuation_steps or None,
                )
                call.message.metadata.update(metadata)
                if metadata:
                    call.message.finish_reason = call.finish_reason
                if turn_id is not None:
                    call.message.turn_id = turn_id
                if not background and not metadata:
                    await self._apply_structured_output(
                        call.message, output_config, status=call.finish_reason, model=call.model
                    )
            return call.message
        finally:
            self.reset_request_tools(token)

    async def ask_stream(
        self,
        prompt: str,
        model: Optional[Union[str, Gemini4Model]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        system_prompt: Optional[str] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: Optional[bool] = None,
        use_thinking: Optional[bool] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        previous_interaction_id: Optional[str] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = None,
        store: Optional[bool] = None,
        automatic_continuation: Optional[bool] = None,
        google_search: bool = False,
        code_execution: bool = False,
        url_context: bool = False,
        file_search_store_names: Optional[List[str]] = None,
        mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
        max_iterations: int = 15,
        timeout: Optional[float] = None,
        continuation_token: Optional[str] = None,
        continuation_steps: Optional[Sequence[Any]] = None,
        **kwargs: Any,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream text deltas and a terminal ``AIMessage``; arguments follow :meth:`ask`."""
        del temperature, use_thinking
        turn_id = kwargs.pop("turn_id", None)
        prior_steps = self._normalize_continuation_steps(continuation_steps, continuation_token=continuation_token)

        async def _produce(queue: asyncio.Queue) -> None:
            payload, output_config, resolved_max_tokens = await self._prepare_request(
                prompt,
                model=model,
                max_tokens=max_tokens,
                files=files,
                media=media,
                system_prompt=system_prompt,
                structured_output=structured_output,
                history=history,
                tools=tools,
                use_tools=use_tools,
                thinking_level=thinking_level,
                previous_interaction_id=previous_interaction_id,
                environment=environment,
                background=False,
                store=store,
                automatic_continuation=automatic_continuation,
                continuation_token=continuation_token,
                builtin_tools={
                    "google_search": google_search,
                    "code_execution": code_execution,
                    "url_context": url_context,
                    "file_search_store_names": file_search_store_names,
                    "mcp_servers": mcp_servers,
                },
                extra=kwargs,
            )
            async with self._lifecycle(
                payload["model"], system_prompt=system_prompt, has_tools="tools" in payload
            ) as call:
                client = await self._ensure_client(model=payload["model"])
                state = await self._stream_rounds(
                    call,
                    client,
                    payload,
                    queue,
                    max_tokens=resolved_max_tokens,
                    timeout=timeout,
                    max_rounds=max_iterations,
                    label="streaming interaction",
                    continuation_steps=prior_steps,
                )
                call.message = self._message_from_interaction(
                    prompt=prompt,
                    model=call.model,
                    interaction=state.interaction or {},
                    text="".join(call.text),
                    reasoning="".join(call.reasoning) or None,
                    usage=call.usage,
                    tool_calls=call.tool_calls,
                    output_config=output_config,
                    media=self._stream_media(call, state),
                    continuation_steps=call.continuation_steps or None,
                )
                if turn_id is not None:
                    call.message.turn_id = turn_id
                await self._apply_structured_output(call.message, output_config, status=state.status, model=call.model)
            await queue.put(("item", call.message))

        async with contextlib.aclosing(self._relay_stream(tools, _produce)) as items:
            async for item in items:
                yield item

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
        media: Optional[Sequence[MediaInput]] = None,
        use_tools: bool = False,
        tools: Optional[list] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> InvokeResult:
        """Stateless Gemini 4 invocation via ``client.aio.interactions.create(store=False)``.

        Raises:
            TruncatedResponseError: If the provider did not finish the response.
            InvokeError: For any other provider or tool-loop failure.
        """
        del temperature
        requested_model = model.value if isinstance(model, Gemini4Model) else model
        resolved_model = gemini4_io.validate_gemini4_model(
            self._resolve_invoke_model(requested_model), default=self._default_model
        )
        token = self.bind_request_tools(tools if use_tools else None)
        try:
            resolved_max_tokens = self._resolve_invoke_max_tokens(max_tokens=max_tokens, model=resolved_model)
            output_config = self._build_invoke_structured_config(output_type, structured_output)
            level = thinking_level if thinking_level is not None else self.thinking_level
            if output_config is not None and level is None:
                level = "low"
            payload = self._request_payload(
                model=resolved_model,
                interaction_input=await self._build_interaction_input(prompt, history=None, files=files, media=media),
                store=False,
                continuation=self._effective_continuation(None, False),
                tools=self._build_tools(self._resolve_function_sources(tools) if use_tools else ()),
                generation_config=self._generation_config(resolved_model, level, resolved_max_tokens),
                response_format=self._build_response_format(output_config),
                system_prompt=system_prompt,
            )
            async with self._lifecycle(
                resolved_model, system_prompt=system_prompt, has_tools="tools" in payload
            ) as call:
                client = await self._ensure_client(model=resolved_model)
                interaction, text, _ = await self._run_rounds(
                    call,
                    client,
                    payload,
                    max_tokens=resolved_max_tokens,
                    timeout=timeout,
                    max_rounds=self._invoke_max_tool_rounds,
                    label="invoke tool loop",
                )
                if call.finish_reason in ("incomplete", "requires_continuation"):
                    raise TruncatedResponseError(
                        f"Gemini model {call.model!r} did not finish the response ({call.finish_reason})",
                        finish_reason=call.finish_reason,
                        model=call.model,
                    )
                output: Any = self._maybe_scrub(text, tool_name="gemini_client")
                if output_config is not None:
                    output = await self._parse_structured_output(
                        output, output_config, finish_reason=call.finish_reason, model=call.model
                    )
                result = self._build_invoke_result(
                    output=output,
                    output_type=output_config.output_type if output_config is not None else None,
                    model=call.model,
                    usage=call.usage,
                    raw_response=self._raw_response(interaction, call.media) if self.enable_redaction else interaction,
                )
            result.usage.estimated_cost = call.usage.estimated_cost
            return result
        except (HumanInteractionInterrupt, InvokeError):
            raise
        except Exception as exc:
            raise self._handle_invoke_error(exc) from exc
        finally:
            self.reset_request_tools(token)

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> AIMessage:
        """Answer the suspended function call and finish the interrupted tool round.

        States written by this client restore the original request configuration, the results of the
        calls that had already run and the calls still pending. Request-scoped tool objects cannot be
        serialized, so a pending call to one that is not registered on the client returns a tool error.
        """
        interaction_id = state.get("interaction_id") or state.get("provider_interaction_id")
        tool_call_id = state.get("tool_call_id")
        saved: Dict[str, Any] = state.get("gemini") or {}
        request: Dict[str, Any] = dict(saved.get("request") or {})
        stored = request.get("store", True)
        if stored and not interaction_id:
            raise ValueError("Missing interaction_id in Gemini resume state")
        if not tool_call_id:
            raise ValueError("Missing tool_call_id in Gemini resume state")

        state_model = state.get("model")
        resolved_model = gemini4_io.validate_gemini4_model(
            state_model if state_model is not None else self.model, default=self._default_model
        )
        max_tokens = self._resolve_max_tokens(model=resolved_model)
        token = self.bind_request_tools(None)
        try:
            if not request:
                sources = self._resolve_function_sources(None) if self.enable_tools else ()
                request = self._request_payload(
                    model=resolved_model,
                    interaction_input=[],
                    store=True,
                    continuation=self.automatic_continuation,
                    tools=self._build_tools(sources),
                    generation_config=self._generation_config(resolved_model, None, max_tokens),
                )
            request["automatic_continuation"] = self._effective_continuation(
                request.get("automatic_continuation"), False
            )
            request["background"] = False
            max_tokens = (request.get("generation_config") or {}).get("max_output_tokens", max_tokens)
            replay: List[Dict[str, Any]] = list(saved.get("replay") or [])
            results: List[Dict[str, Any]] = list(saved.get("pending_results") or [])
            results.append(
                self._function_result(
                    str(tool_call_id),
                    str(state.get("tool_name") or "handoff_to_human"),
                    self._maybe_scrub(user_input, tool_name="human_input"),
                    is_error=False,
                )
            )
            stop_tools = set(saved.get("stop_tools") or ())
            tool_context = {"session_id": session_id}
            restored = [ToolCall(**item) for item in saved.get("tool_calls") or ()]
            async with self._lifecycle(
                resolved_model,
                system_prompt=request.get("system_instruction"),
                has_tools="tools" in request,
            ) as call:
                call.tool_calls.extend(restored)
                client = await self._ensure_client(model=resolved_model)
                stop_requested = await self._execute_calls(
                    call,
                    saved.get("remaining_calls") or [],
                    payload=request,
                    interaction_id=interaction_id,
                    results=results,
                    replay=replay,
                    stop_tools=stop_tools,
                    stop_requested=bool(saved.get("stop_requested")),
                    tool_context=tool_context,
                )
                request["input"] = []
                payload = self._follow_up_payload(
                    request,
                    results=results,
                    interaction_id=str(interaction_id) if interaction_id else None,
                    replay=replay,
                    stop_requested=stop_requested,
                )
                interaction, text, reasoning = await self._run_rounds(
                    call,
                    client,
                    payload,
                    max_tokens=max_tokens,
                    timeout=None,
                    max_rounds=self._invoke_max_tool_rounds,
                    label="resume tool loop",
                    stop_tools=stop_tools,
                    tool_context=tool_context,
                    replay=replay,
                    allow_fallback=False,
                )
                call.message = self._message_from_interaction(
                    prompt=user_input,
                    model=call.model,
                    interaction=interaction,
                    text=text,
                    reasoning=reasoning,
                    usage=call.usage,
                    tool_calls=call.tool_calls,
                    output_config=None,
                    media=call.media or None,
                )
                if "agent" in request:
                    _, environment_id = self._build_managed_environment(request.get("environment"), None)
                    handle = gemini4_io.interaction_to_handle(interaction)
                    call.message.metadata.update(
                        {"agent": request["agent"], "environment_id": handle.environment_id or environment_id}
                    )
                if request.get("response_format") is not None:
                    self._apply_resumed_json(call.message, status=call.finish_reason, model=call.model)
            return call.message
        finally:
            self.reset_request_tools(token)

    def _apply_resumed_json(self, message: AIMessage, *, status: Optional[str], model: str) -> None:
        """Decode a resumed structured response; the original Python type is not part of the state."""
        if status == "requires_continuation":
            return
        self._raise_if_truncated(status, model=model)
        try:
            decoded = json.loads(message.response or "")
        except json.JSONDecodeError:
            self.logger.warning("Resumed Gemini response is not valid JSON; returning it as text.")
            return
        message.is_structured = True
        message.output = decoded
        message.data = decoded
        message.structured_output = decoded

    def _safe_handle(self, interaction: Any) -> InteractionHandle:
        """Return the interaction snapshot with its model text and errors redacted."""
        handle = gemini4_io.interaction_to_handle(interaction)
        if not self.enable_redaction:
            return handle
        text = handle.output_text
        return handle.model_copy(
            update={
                "output_text": self._maybe_scrub(text, tool_name="gemini_client") if text else None,
                "errors": [self._maybe_scrub(error, tool_name="gemini_client") for error in handle.errors],
            }
        )

    async def _report_collected(self, interaction_id: str, model: str, usage: CompletionUsage, status: str) -> None:
        """Report the usage and cost of a collected background interaction, once per client."""
        if interaction_id in self._reported_interactions:
            cost = self._compute_call_cost(
                self.client_name,
                model,
                usage.prompt_tokens,
                usage.completion_tokens,
                cached_input_tokens=usage.cache_read_tokens,
            )
        else:
            self._remember_reported(interaction_id)
            trace = self._emit_before_call(
                client_name=self.client_name,
                model=model,
                temperature=None,
                system_prompt=None,
                has_tools=False,
                parent_trace=None,
            )
            cost = await self._emit_after_call(
                trace,
                client_name=self.client_name,
                model=model,
                duration_ms=0.0,
                input_tokens=usage.prompt_tokens,
                output_tokens=usage.completion_tokens,
                finish_reason=status,
                usage=usage,
            )
        if cost is not None:
            usage.estimated_cost = cost

    async def get_interaction(self, interaction_id: str, *, include_input: bool = False) -> InteractionHandle:
        """Fetch current status/output of an interaction via ``client.aio.interactions.get``."""
        client = await self._ensure_client()
        interaction = await client.aio.interactions.get(interaction_id, include_input=include_input)
        return self._safe_handle(interaction)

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
        terminal_statuses = {"completed", "requires_action", "requires_continuation", "incomplete", "budget_exceeded"}
        while True:
            interaction = await await_before_deadline(
                lambda: client.aio.interactions.get(interaction_id, include_input=False)
            )
            handle = gemini4_io.interaction_to_handle(interaction)
            if handle.status in terminal_statuses | {"failed", "cancelled"}:
                text, reasoning, _, _, usage = gemini4_io.extract_interaction_outputs(interaction)
                await self._report_collected(interaction_id, handle.model or self.model, usage, handle.status)
            if handle.status in {"failed", "cancelled"}:
                raise RuntimeError(f"Gemini interaction {interaction_id!r} ended with status {handle.status!r}")
            if handle.status in terminal_statuses:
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

    async def cancel_interaction(self, interaction_id: str) -> InteractionHandle:
        """Cancel an in-progress interaction via ``client.aio.interactions.cancel``."""
        client = await self._ensure_client()
        interaction = await client.aio.interactions.cancel(interaction_id)
        return self._safe_handle(interaction)

    async def delete_interaction(self, interaction_id: str) -> None:
        """Delete a stored interaction via ``client.aio.interactions.delete``."""
        client = await self._ensure_client()
        await client.aio.interactions.delete(interaction_id)


def _reject_legacy(method: str) -> NoReturn:
    """Reject an inherited feature that ``GeminiClient`` does not implement."""
    raise NotImplementedError(f"GeminiClient does not support {method}(); use GoogleGenAIClient")


def _legacy_stub(method: str, kind: str) -> Callable[..., Any]:
    """Build a replacement for an inherited method that keeps its calling convention."""

    def sync_stub(self: GeminiClient, *args: Any, **kwargs: Any) -> NoReturn:
        _reject_legacy(method)

    async def async_stub(self: GeminiClient, *args: Any, **kwargs: Any) -> NoReturn:
        _reject_legacy(method)

    async def stream_stub(self: GeminiClient, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        _reject_legacy(method)
        yield

    stub = {"sync": sync_stub, "async": async_stub, "stream": stream_stub}[kind]
    stub.__name__ = method
    stub.__doc__ = f"Unsupported: ``{method}`` is only available on ``GoogleGenAIClient``."
    return stub


for _kind, _methods in (
    ("async", _LEGACY_ASYNC_METHODS),
    ("stream", _LEGACY_STREAM_METHODS),
    ("sync", _LEGACY_SYNC_METHODS),
):
    for _method in _methods:
        setattr(GeminiClient, _method, _legacy_stub(_method, _kind))
