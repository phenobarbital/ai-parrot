"""Shared request, tool-loop, streaming and lifecycle engine for the Gemini 4 client."""

import asyncio
import contextlib
import copy
import dataclasses
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, FrozenSet, List, Optional, Sequence, Set, Union

import pandas as pd
from google.genai import errors as genai_errors
from pydantic import BaseModel

from parrot.human.journal import HitlAuditUnavailable
from parrot.clients.base import AbstractClient
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError
from parrot.memory.render import HistoryMessage
from parrot.models import AIMessage, CompletionUsage, StructuredOutputConfig, ToolCall
from parrot.tools.abstract import ToolResult

from . import gemini4_io
from .gemini4_io import MediaInput

_MAX_FRAME_ROWS = 500
_MAX_REPORTED_INTERACTIONS = 1000
#: Statuses whose usage is final, so collecting the interaction again must not report it twice.
_COLLECTED_STATUSES = frozenset({"completed", "requires_action", "requires_continuation", "incomplete"})
#: Provider step fields that are identifiers or opaque payloads; rewriting them would corrupt a replay.
_OPAQUE_STEP_FIELDS = frozenset({"type", "id", "call_id", "name", "signature", "mime_type"})
_CIRCULAR_MARKER = "<circular reference>"
_MEDIA_BLOCK_TYPES = frozenset({"audio", "document", "image", "video"})
_OPAQUE_MEDIA_FIELDS = frozenset({"type", "mime_type", "data", "signature"})
#: Statuses that mean a foreground request has no result yet.
_UNFINISHED_STATUSES = frozenset({"in_progress", "queued", "idle"})
_TRUNCATION_MARKER = "\n...[TRUNCATED]"
#: Request keys that are rebuilt per round or may carry credentials, so they never enter a suspension state.
_UNPERSISTED_FIELDS = frozenset(
    {"input", "previous_interaction_id", "continuation_token", "stream", "extra_headers", "extra_query", "extra_body"}
)
_RAW_IDENTITY_FIELDS = ("id", "status", "model", "agent", "environment_id", "previous_interaction_id")


@dataclass
class Gemini4Call:
    """Mutable state of one public client call, spanning all of its provider rounds."""

    model: str
    usage: CompletionUsage = field(default_factory=CompletionUsage)
    tool_calls: List[ToolCall] = field(default_factory=list)
    media: List[Dict[str, Any]] = field(default_factory=list)
    text: List[str] = field(default_factory=list)
    reasoning: List[str] = field(default_factory=list)
    pending_text: str = ""
    counted_usage: Set[str] = field(default_factory=set)
    finish_reason: Optional[str] = None
    partial: Any = None
    continuation_steps: List[Dict[str, Any]] = field(default_factory=list)
    message: Optional[AIMessage] = None


@dataclass
class StreamRound:
    """Events collected from one streamed provider request."""

    interaction_id: Optional[str] = None
    status: Optional[str] = None
    interaction: Any = None
    calls: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    order: List[str] = field(default_factory=list)
    fragments: Dict[str, List[str]] = field(default_factory=dict)
    text: List[str] = field(default_factory=list)
    signatures: List[str] = field(default_factory=list)


class Gemini4RuntimeMixin:
    """Engine shared by every request path of ``GeminiClient``."""

    #: ``incomplete`` and ``budget_exceeded`` interactions are cut off, so structured parsing must not run on them.
    TRUNCATED_FINISH_REASONS: FrozenSet[str] = AbstractClient.TRUNCATED_FINISH_REASONS | {
        "incomplete",
        "budget_exceeded",
    }
    _FAILED_STATUSES: FrozenSet[str] = frozenset({"failed", "cancelled", "budget_exceeded"})
    _NATIVE_REQUEST_FIELDS: FrozenSet[str] = frozenset(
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

    # ------------------------------------------------------------------ values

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

    def _plain_dict(self, value: Any) -> Dict[str, Any]:
        """Return ``value`` as a plain dictionary, wrapping scalars."""
        plain = self._plain_response_value(value)
        return plain if isinstance(plain, dict) else {"value": plain}

    def _raw_response(self, interaction: Any, media: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        """Return the provider payload, or only its identity and counters when redaction is enabled.

        Provider payloads repeat the model text in several places, so a redacting client omits all of
        them instead of trying to scrub an open-ended structure.
        """
        plain = self._plain_dict(interaction)
        if not self.enable_redaction:
            return plain
        safe = {key: plain[key] for key in _RAW_IDENTITY_FIELDS if key in plain}
        if "usage" in plain:
            safe["usage"] = plain["usage"]
        if media:
            safe["media_outputs"] = self._plain_response_value(list(media))
        return safe

    # ------------------------------------------------------------------ request

    def _native_request_fields(self, extra: Dict[str, Any]) -> Dict[str, Any]:
        """Keep native request fields and drop framework-only keyword arguments."""
        dropped = sorted(set(extra) - self._NATIVE_REQUEST_FIELDS)
        if dropped:
            self.logger.debug("Gemini request ignores non-native arguments: %s", ", ".join(dropped))
        return {key: value for key, value in extra.items() if key in self._NATIVE_REQUEST_FIELDS}

    def _effective_continuation(self, requested: Optional[bool], background: bool) -> bool:
        """Resolve automatic continuation for one request.

        The SDK requires it for background requests. A ``GenerationBudget`` disables it otherwise,
        because continuation hops are extra provider requests that the budget could not reserve.
        """
        if background:
            return True
        enabled = self.automatic_continuation if requested is None else requested
        if enabled and self.generation_budget is not None:
            self.logger.debug("Gemini automatic continuation is disabled while a generation budget is active.")
            return False
        return enabled

    @staticmethod
    def _request_payload(
        *,
        model: str,
        interaction_input: Union[str, List[Dict[str, Any]]],
        store: bool,
        continuation: bool,
        background: bool = False,
        tools: Optional[List[Dict[str, Any]]] = None,
        generation_config: Optional[Dict[str, Any]] = None,
        response_format: Optional[Dict[str, Any]] = None,
        system_prompt: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        environment: Any = None,
    ) -> Dict[str, Any]:
        """Build a model request, leaving unset optional fields out."""
        payload: Dict[str, Any] = {
            "model": model,
            "input": interaction_input,
            "store": store,
            "automatic_continuation": continuation,
            "background": background,
        }
        optional = {
            "tools": tools or None,
            "generation_config": generation_config,
            "response_format": response_format,
            "system_instruction": system_prompt,
            "previous_interaction_id": previous_interaction_id,
            "environment": environment,
        }
        payload.update({key: value for key, value in optional.items() if value is not None})
        return payload

    async def _build_interaction_input(
        self,
        prompt: str,
        *,
        history: Optional[Sequence[HistoryMessage]],
        files: Optional[List[Union[str, Path]]],
        media: Optional[Sequence[MediaInput]],
    ) -> Union[str, List[Dict[str, Any]]]:
        """Build input without doing local file reads on the event loop."""
        arguments: Dict[str, Any] = {"history": history, "files": files, "media": media}
        if bool(files) or any(item.path is not None for item in media or ()):
            return await asyncio.to_thread(gemini4_io.build_interaction_input, prompt, **arguments)
        return gemini4_io.build_interaction_input(prompt, **arguments)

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
        google_search: bool = False,
        code_execution: bool = False,
        url_context: bool = False,
        file_search_store_names: Optional[List[str]] = None,
        mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Convert registered tool objects and preserve caller-provided wire dicts."""
        converted = gemini4_io.build_interaction_tools(
            [source for source in tool_sources if not isinstance(source, dict)],
            sanitize_name=self._register_sanitized_name,
            prepare_schema=self._prepare_tool_json_schema,
            google_search=google_search,
            code_execution=code_execution,
            url_context=url_context,
            file_search_store_names=file_search_store_names,
            mcp_servers=mcp_servers,
        )
        return [*converted, *(dict(source) for source in tool_sources if isinstance(source, dict))]

    async def _reserve_interaction_budget(self, payload: Dict[str, Any], *, max_tokens: Optional[int]) -> None:
        """Cap the request output and reserve its exact serialized form before it reaches the SDK.

        Raises:
            InvokeError: If the payload targets a managed agent whose output cannot be capped.
        """
        budget = self.generation_budget
        if budget is None:
            return
        if payload.get("extra_body"):
            raise InvokeError("extra_body can override the capped request; it is not allowed with a generation budget")
        if "agent" in payload:
            config = dict(payload.get("agent_config") or {})
            if config.get("type") != "antigravity":
                raise InvokeError(
                    f"A generation budget cannot cap managed agent type {config.get('type')!r}; "
                    "only 'antigravity' accepts max_total_tokens"
                )
            limits = (config.get("max_total_tokens"), max_tokens, budget.max_output_tokens)
            output_tokens = min(limit for limit in limits if limit is not None)
            config["max_total_tokens"] = output_tokens
            payload["agent_config"] = config
        else:
            generation_config = dict(payload.get("generation_config") or {})
            limits = (generation_config.get("max_output_tokens"), max_tokens, budget.max_output_tokens)
            output_tokens = min(limit for limit in limits if limit is not None)
            generation_config["max_output_tokens"] = output_tokens
            payload["generation_config"] = generation_config
        request_bytes = len(
            json.dumps(
                payload,
                default=self._budget_json_default,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        )
        await budget.reserve(request_bytes=request_bytes, output_tokens=output_tokens)

    async def _create_interaction(
        self,
        call: Gemini4Call,
        client: Any,
        payload: Dict[str, Any],
        *,
        max_tokens: Optional[int],
        timeout: Optional[float],
        allow_fallback: bool,
        **options: Any,
    ) -> Any:
        """Reserve and send one request, retrying a first-turn capacity error once on the fallback model."""
        await self._reserve_interaction_budget(payload, max_tokens=max_tokens)
        try:
            return await client.aio.interactions.create(timeout=timeout, **options, **payload)
        except genai_errors.ContinuationInterruptedError:
            raise
        except Exception as exc:
            model = payload.get("model")
            continued = payload.get("previous_interaction_id") or payload.get("continuation_token")
            if not allow_fallback or model is None or continued or not self._should_use_fallback(model, exc):
                raise
            fallback = gemini4_io.validate_gemini4_model(self._fallback_model, default=model)
            self.logger.warning("Gemini model %r is unavailable (%s); retrying once with %r.", model, exc, fallback)
            payload["model"] = call.model = fallback
            await self._reserve_interaction_budget(payload, max_tokens=max_tokens)
            return await client.aio.interactions.create(timeout=timeout, **options, **payload)

    # ------------------------------------------------------------------ rounds

    @staticmethod
    def _replay_input(interaction_input: Union[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        """Normalize an initial interaction input into stateless replay steps."""
        if isinstance(interaction_input, list):
            return list(interaction_input)
        return [{"type": "user_input", "content": [{"type": "text", "text": interaction_input}]}]

    def _normalize_continuation_steps(
        self,
        steps: Optional[Sequence[Any]],
        *,
        continuation_token: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Validate and convert caller-supplied pre-token steps for stateless follow-up replay.

        Raises:
            ValueError: If ``steps`` is not a sequence of mappings/step objects, or if non-empty
                steps are supplied without ``continuation_token``.
        """
        if steps is None:
            return []
        if isinstance(steps, (str, bytes, dict)) or not isinstance(steps, Sequence):
            raise ValueError("continuation_steps must be a sequence of provider steps")
        normalized: List[Dict[str, Any]] = []
        for step in steps:
            plain = self._plain_response_value(step)
            if not isinstance(plain, dict):
                raise ValueError("Each continuation step must be a mapping or provider step object")
            normalized.append(plain)
        if normalized and continuation_token is None:
            raise ValueError("continuation_steps requires continuation_token")
        return normalized

    @classmethod
    def _initial_replay(
        cls,
        interaction_input: Union[str, List[Dict[str, Any]]],
        continuation_steps: Sequence[Dict[str, Any]] = (),
    ) -> List[Dict[str, Any]]:
        """Seed stateless replay with the original input and any steps generated before the token."""
        return [*cls._replay_input(interaction_input), *continuation_steps]

    def _interaction_steps(self, interaction: Any) -> List[Dict[str, Any]]:
        """Return provider output steps suitable for a later stateless request."""
        steps = interaction.get("steps") if isinstance(interaction, dict) else getattr(interaction, "steps", None)
        return [self._plain_dict(step) for step in steps or ()]

    @staticmethod
    def _interaction_id(interaction: Any) -> Optional[str]:
        """Return the provider identifier of an interaction."""
        return getattr(interaction, "id", None) or getattr(interaction, "interaction_id", None)

    @staticmethod
    def _follow_up_payload(
        payload: Dict[str, Any],
        *,
        results: List[Dict[str, Any]],
        interaction_id: Optional[str],
        replay: List[Dict[str, Any]],
        stop_requested: bool,
    ) -> Dict[str, Any]:
        """Build the request that returns tool results, keeping the original request configuration.

        Stored interactions are continued by id. Unstored ones cannot be referenced, so the whole
        exchange in ``replay`` is sent again.
        """
        follow_up = {key: value for key, value in payload.items() if key not in ("input", "continuation_token")}
        follow_up["background"] = False
        if stop_requested:
            follow_up.pop("tools", None)
        if follow_up.get("store"):
            if interaction_id is None:
                raise InvokeError("Gemini tool call did not provide an interaction id")
            follow_up["previous_interaction_id"] = interaction_id
            follow_up["input"] = results
        else:
            replay.extend(results)
            follow_up["input"] = list(replay)
        return follow_up

    @staticmethod
    def _remote_environment(environment: Any, environment_id: str) -> Dict[str, Any]:
        """Return the wire form that attaches a request to an existing remote environment."""
        wire = dict(environment) if isinstance(environment, dict) else {}
        wire["type"] = "remote"
        wire["environment_id"] = environment_id
        return wire

    def _pin_agent_environment(self, payload: Dict[str, Any], interaction: Any) -> Dict[str, Any]:
        """Keep managed-agent tool rounds in the sandbox the provider just used."""
        if "agent" not in payload:
            return payload
        environment_id = gemini4_io.interaction_to_handle(interaction or {}).environment_id
        environment = payload.get("environment")
        if environment_id is None or environment == environment_id:
            return payload
        wire = self._remote_environment(environment, environment_id)
        wire.pop("sources", None)
        return {**payload, "environment": wire}

    @staticmethod
    def _fields_of(value: Any) -> Optional[Dict[Any, Any]]:
        """Return the members of a value that may wrap a DataFrame, or ``None`` for a leaf."""
        if isinstance(value, dict):
            return value
        if isinstance(value, (list, tuple)):
            return dict(enumerate(value))
        if isinstance(value, ToolResult):
            return {"result": value.result}
        if isinstance(value, BaseModel):
            return dict(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            # Fields hidden from the repr stay hidden.
            return {item.name: getattr(value, item.name) for item in dataclasses.fields(value) if item.repr}
        return None

    @classmethod
    def _contains_frame(cls, value: Any) -> bool:
        """Whether a DataFrame is reachable from ``value``; safe on cyclic structures."""
        pending, seen = [value], set()
        while pending:
            item = pending.pop()
            if isinstance(item, pd.DataFrame):
                return True
            if id(item) in seen:
                continue
            seen.add(id(item))
            members = cls._fields_of(item)
            if members is not None:
                pending.extend(members.values())
        return False

    def _frames_to_records(self, value: Any, active: frozenset = frozenset()) -> Any:
        """Replace DataFrames at any depth with at most ``_MAX_FRAME_ROWS`` records, never a repr.

        A value without a DataFrame inside is returned unchanged. Models are converted through
        ``model_dump()``, so excluded fields and custom serializers keep applying.
        """
        if isinstance(value, pd.DataFrame):
            if len(value) > _MAX_FRAME_ROWS:
                self.logger.warning("DataFrame has %d rows, truncating to %d.", len(value), _MAX_FRAME_ROWS)
            return value.head(_MAX_FRAME_ROWS).to_dict(orient="records")
        if not self._contains_frame(value):
            return value
        if id(value) in active:
            return _CIRCULAR_MARKER
        active = active | {id(value)}
        if isinstance(value, ToolResult):
            return value.model_copy(update={"result": self._frames_to_records(value.result, active)})
        if isinstance(value, BaseModel):
            try:
                dumped = value.model_dump()
            except (ValueError, RecursionError):
                return _CIRCULAR_MARKER
            return self._frames_to_records(dumped, active)
        if isinstance(value, (list, tuple)):
            return [self._frames_to_records(item, active) for item in value]
        return {key: self._frames_to_records(item, active) for key, item in self._fields_of(value).items()}

    def _wire_tool_result(self, value: Any) -> str:
        """Encode a value as the string form of ``FunctionResultStep.result``, within the size limit."""
        if not isinstance(value, str):
            value = json.dumps(
                value,
                default=lambda item: item.model_dump(mode="json") if hasattr(item, "model_dump") else str(item),
                ensure_ascii=False,
            )
        limit = self.MAX_TOOL_RESULT_CHARS
        if len(value) > limit + len(_TRUNCATION_MARKER):
            value = value[:limit] + _TRUNCATION_MARKER
        return value

    def _function_result(self, call_id: str, name: str, value: Any, *, is_error: bool) -> Dict[str, Any]:
        """Serialize, redact and bound one tool outcome as a function-result step."""
        processed = self._process_tool_result_for_api(self._frames_to_records(value), tool_name=name)
        if "result" in processed and set(processed) <= {"result", "error"}:
            processed = processed["result"]
        return {
            "type": "function_result",
            "call_id": call_id,
            "name": name,
            "result": self._wire_tool_result(processed),
            "is_error": is_error,
        }

    @staticmethod
    def _decode_json(text: str, error: str) -> Any:
        """Decode provider JSON. The error is not chained: ``JSONDecodeError.doc`` holds the raw text."""
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        raise InvokeError(error)

    @classmethod
    def _call_arguments(cls, function_call: Dict[str, Any]) -> Dict[str, Any]:
        """Decode the arguments of a provider function call."""
        name = function_call.get("name", "")
        arguments = function_call.get("arguments", {})
        if isinstance(arguments, str):
            arguments = cls._decode_json(arguments, f"Gemini function call {name!r} has invalid JSON arguments")
        if not isinstance(arguments, dict):
            raise InvokeError(f"Gemini function call {name!r} has non-object arguments")
        return arguments

    @staticmethod
    def _is_media_block(block: Any) -> bool:
        """Whether a dict is a content block carrying inline media."""
        return isinstance(block, dict) and block.get("type") in _MEDIA_BLOCK_TYPES and "data" in block

    def _scrub_step(self, step: Any) -> Any:
        """Redact one replay step or content block, keeping only its opaque envelope fields.

        Everything else is scrubbed as a whole object, so rules keyed on field names apply.
        """
        if not isinstance(step, dict):
            return self._maybe_scrub(step, tool_name="gemini_client")
        # A media block keeps its payload; any other text it carries is redacted.
        opaque = _OPAQUE_MEDIA_FIELDS if self._is_media_block(step) else _OPAQUE_STEP_FIELDS
        kept = {key: item for key, item in step.items() if key in opaque and not isinstance(item, (dict, list))}
        blocks = {
            key: [self._scrub_step(block) for block in step[key]]
            for key in ("content", "summary")
            if isinstance(step.get(key), list)
        }
        if isinstance(step.get("result"), list):
            # Native tool results can carry media blocks; other entries are tool data, redacted whole.
            blocks["result"] = [
                (
                    self._scrub_step(item)
                    if self._is_media_block(item)
                    else self._maybe_scrub(copy.deepcopy(item), tool_name="gemini_client")
                )
                for item in step["result"]
            ]
        rest = {key: item for key, item in step.items() if key not in kept and key not in blocks}
        merged = {**(self._maybe_scrub(copy.deepcopy(rest), tool_name="gemini_client") if rest else {})}
        merged.update(kept)
        merged.update(blocks)
        return {key: merged[key] for key in step if key in merged}

    def _persisted_call(self, function_call: Dict[str, Any]) -> Dict[str, Any]:
        """Return a pending call for the suspension state.

        Under redaction a call whose arguments held a secret is marked, so ``resume()`` reports an
        error to the model instead of running the tool with altered arguments.
        """
        if not self.enable_redaction:
            return function_call
        arguments = function_call.get("arguments", {})
        if isinstance(arguments, str):
            with contextlib.suppress(json.JSONDecodeError):
                arguments = json.loads(arguments)
        safe = self._maybe_scrub(copy.deepcopy(arguments), tool_name=str(function_call.get("name", "")))
        if safe == arguments:
            return function_call
        return {**function_call, "arguments": safe, "redacted": True}

    async def _execute_calls(
        self,
        call: Gemini4Call,
        function_calls: Sequence[Dict[str, Any]],
        *,
        payload: Dict[str, Any],
        interaction_id: Optional[str],
        results: List[Dict[str, Any]],
        replay: List[Dict[str, Any]],
        stop_tools: Set[str],
        stop_requested: bool = False,
        tool_context: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Run one round of function calls, appending their results to ``results``.

        A human-in-the-loop interruption stores the finished results, the calls still to run and the
        request configuration in ``exc.state`` so that ``resume()`` can complete the same round.

        Returns:
            Whether a tool listed in ``stop_tools`` has succeeded in this round.
        """
        for position, function_call in enumerate(function_calls):
            call_id = str(function_call.get("call_id", ""))
            name = str(function_call.get("name", ""))
            if function_call.get("redacted"):
                error = "The arguments were redacted while the run was suspended; request the call again."
                results.append(self._function_result(call_id, name, error, is_error=True))
                call.tool_calls.append(ToolCall(id=call_id, name=name, arguments={}, error=error))
                continue
            arguments = self._call_arguments(function_call)
            # The tool receives the model's arguments; the returned record keeps a redacted copy.
            recorded = self._maybe_scrub(copy.deepcopy(arguments), tool_name=name)
            tool_call = ToolCall(id=call_id, name=name, arguments=recorded)
            try:
                result = await self._execute_tool(name, arguments, tool_context=tool_context)
            except HumanInteractionInterrupt as exc:
                request = {key: value for key, value in payload.items() if key not in _UNPERSISTED_FIELDS}
                if not payload.get("store") and payload.get("previous_interaction_id"):
                    request["previous_interaction_id"] = payload["previous_interaction_id"]
                earlier = getattr(exc, "state", None) or {}
                remaining = [self._persisted_call(item) for item in function_calls[position + 1 :]]
                kept = [] if payload.get("store") else replay
                if self.enable_redaction:
                    # The tool may have built its question and state from the model's arguments.
                    exc.prompt = self._maybe_scrub(exc.prompt, tool_name=name)
                    exc.message = exc.prompt  # ``ParrotError.__str__`` renders ``message``.
                    earlier = self._maybe_scrub(earlier, tool_name=name)
                    kept = [self._scrub_step(step) for step in kept]
                    # An exception chained inside the tool can quote the raw arguments.
                    exc.__cause__ = exc.__context__ = None
                exc.state = {
                    **earlier,
                    "model": call.model,
                    "interaction_id": interaction_id,
                    "provider_interaction_id": interaction_id,
                    "tool_call_id": call_id,
                    "tool_name": name,
                    "gemini": self._plain_response_value(
                        {
                            "request": request,
                            "pending_results": results,
                            "remaining_calls": remaining,
                            "replay": kept,
                            "stop_tools": sorted(stop_tools),
                            "stop_requested": stop_requested,
                            "tool_calls": self._saved_tool_calls(call.tool_calls),
                        }
                    ),
                }
                exc.tool_call_id = call_id
                raise
            except HitlAuditUnavailable:
                raise
            except Exception as exc:
                tool_call.error = str(self._maybe_scrub(str(exc), tool_name=name))
                results.append(self._function_result(call_id, name, tool_call.error, is_error=True))
            else:
                tool_call.result = self._maybe_scrub(result, tool_name=name)
                results.append(self._function_result(call_id, name, tool_call.result, is_error=False))
                stop_requested = stop_requested or name in stop_tools
            call.tool_calls.append(tool_call)
        return stop_requested

    def _saved_tool_calls(self, tool_calls: Sequence[ToolCall]) -> List[Dict[str, Any]]:
        """Serialize finished tool calls for a suspension state."""
        return [
            {
                "id": item.id,
                "name": item.name,
                "arguments": item.arguments,
                "result": (
                    None
                    if item.error
                    else self._function_result(item.id, item.name, item.result, is_error=False)["result"]
                ),
                "error": item.error,
            }
            for item in tool_calls
        ]

    @staticmethod
    def _status_error(message: str, usage: CompletionUsage) -> InvokeError:
        """Build the error for a failed interaction, keeping the tokens it consumed on ``error.usage``."""
        error = InvokeError(message)
        error.usage = usage
        return error

    def _raise_on_failed_status(self, interaction: Any, *, background: bool, usage: CompletionUsage) -> None:
        """Raise ``InvokeError`` for a failed interaction, or an unfinished one in the foreground."""
        status = getattr(interaction, "status", None)
        if status in self._FAILED_STATUSES:
            raise self._status_error(f"Gemini interaction ended with status {status!r}", usage)
        if not background and status in _UNFINISHED_STATUSES:
            raise self._status_error(
                f"Gemini interaction is still {status!r}; use background=True and wait_for_interaction()", usage
            )

    async def _run_rounds(
        self,
        call: Gemini4Call,
        client: Any,
        payload: Dict[str, Any],
        *,
        max_tokens: Optional[int],
        timeout: Optional[float],
        max_rounds: int,
        label: str,
        stop_tools: Optional[Set[str]] = None,
        tool_context: Optional[Dict[str, Any]] = None,
        replay: Optional[List[Dict[str, Any]]] = None,
        continuation_steps: Sequence[Dict[str, Any]] = (),
        allow_fallback: bool = True,
    ) -> tuple[Any, str, Optional[str]]:
        """Send a request and execute function-call rounds until the provider stops asking for tools.

        Returns:
            The last interaction with its text and reasoning.
        """
        replay = self._initial_replay(payload.get("input", []), continuation_steps) if replay is None else replay
        accumulated_steps: List[Dict[str, Any]] = list(continuation_steps)
        for round_index in range(max_rounds + 1):
            try:
                interaction = await self._create_interaction(
                    call,
                    client,
                    payload,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    allow_fallback=allow_fallback and round_index == 0,
                )
            except genai_errors.ContinuationInterruptedError as exc:
                call.partial = getattr(exc, "partial_interaction", None)
                partial_text, _, _, _, partial_usage = gemini4_io.extract_interaction_outputs(call.partial)
                call.usage += partial_usage
                call.continuation_steps = [*accumulated_steps, *self._interaction_steps(call.partial)]
                self._set_interrupt_state(
                    exc,
                    partial_text=partial_text,
                    usage=call.usage,
                    continuation_steps=call.continuation_steps,
                )
                raise
            text, reasoning, function_calls, media, usage = gemini4_io.extract_interaction_outputs(interaction)
            call.usage += usage
            self._raise_on_failed_status(interaction, background=bool(payload.get("background")), usage=call.usage)
            call.usage.extra_usage["rounds"] = round_index + 1
            call.media.extend(media)
            call.finish_reason = getattr(interaction, "status", None)
            if call.finish_reason == "requires_continuation":
                call.continuation_steps = [*accumulated_steps, *self._interaction_steps(interaction)]
                return interaction, text, reasoning
            if payload.get("background") or not function_calls or not payload.get("tools"):
                return interaction, text, reasoning
            if call.finish_reason == "incomplete":
                return interaction, text, reasoning
            if round_index >= max_rounds:
                break
            interaction_id = self._interaction_id(interaction)
            round_steps = self._interaction_steps(interaction) if not payload.get("store") else []
            if not payload.get("store"):
                replay.extend(round_steps)
            payload = self._pin_agent_environment(payload, interaction)
            results: List[Dict[str, Any]] = []
            stop_requested = await self._execute_calls(
                call,
                function_calls,
                payload=payload,
                interaction_id=interaction_id,
                results=results,
                replay=replay,
                stop_tools=stop_tools or set(),
                tool_context=tool_context,
            )
            if not payload.get("store"):
                accumulated_steps.extend(round_steps)
                accumulated_steps.extend(results)
            payload = self._follow_up_payload(
                payload,
                results=results,
                interaction_id=interaction_id,
                replay=replay,
                stop_requested=stop_requested,
            )
        raise self._status_error(f"Gemini {label} exceeded {max_rounds} iterations", call.usage)

    # ------------------------------------------------------------------ messages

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
        media: Optional[List[Dict[str, Any]]] = None,
        continuation_steps: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> AIMessage:
        """Normalize a completed, partial or background interaction into an AI message."""
        scrubbed_text = self._maybe_scrub(text, tool_name="gemini_client")
        status = getattr(interaction, "status", None)
        _, _, function_calls, own_media, _ = gemini4_io.extract_interaction_outputs(interaction)
        media = own_media if media is None else media
        metadata: Dict[str, Any] = {"interaction_id": self._interaction_id(interaction), "status": status}
        if media:
            metadata["media_outputs"] = media
        if status in ("incomplete", "budget_exceeded", "requires_continuation"):
            metadata["truncated"] = True
            self.logger.warning("Gemini model %r returned status %r; the response is truncated.", model, status)
        if status == "requires_continuation":
            metadata["continuation_token"] = getattr(interaction, "continuation_token", None)
            steps = list(continuation_steps) if continuation_steps is not None else self._interaction_steps(interaction)
            if steps:
                metadata["continuation_steps"] = (
                    [self._scrub_step(step) for step in steps] if self.enable_redaction else steps
                )
        if status == "requires_action" and function_calls:
            metadata["pending_function_calls"] = self._maybe_scrub(
                self._plain_response_value(function_calls), tool_name="gemini_client"
            )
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
            raw_response=self._raw_response(interaction, media),
            metadata=metadata,
        )

    async def _apply_structured_output(
        self,
        message: AIMessage,
        output_config: Optional[StructuredOutputConfig],
        *,
        status: Optional[str],
        model: str,
    ) -> None:
        """Parse structured output into ``message``, refusing truncated responses.

        A ``requires_continuation`` result is left unparsed: its metadata carries the token to continue.
        """
        if output_config is None or status == "requires_continuation":
            return
        self._raise_if_truncated(status, model=model)
        if not message.response:
            return
        parsed = await self._parse_structured_output(message.response, output_config, finish_reason=status, model=model)
        message.output = parsed
        message.data = parsed
        message.structured_output = parsed

    def _set_interrupt_state(
        self,
        exc: genai_errors.ContinuationInterruptedError,
        *,
        partial_text: str,
        usage: CompletionUsage,
        continuation_steps: Sequence[Dict[str, Any]] = (),
    ) -> Dict[str, Any]:
        """Attach JSON-safe recovery data to a continuation interruption and return its identifiers."""
        identifiers = {
            "interaction_id": getattr(exc, "interaction_id", None),
            "continuation_token": getattr(exc, "continuation_token", None),
            "continuation_ids": getattr(exc, "continuation_ids", None),
        }
        state: Dict[str, Any] = {
            **(getattr(exc, "state", None) or {}),
            **identifiers,
            "partial_text": self._maybe_scrub(partial_text, tool_name="gemini_client"),
            "usage": usage.model_dump(mode="json"),
        }
        if continuation_steps:
            state["continuation_steps"] = (
                [self._scrub_step(step) for step in continuation_steps]
                if self.enable_redaction
                else list(continuation_steps)
            )
        exc.state = state
        if self.enable_redaction:
            # The SDK object keeps the unredacted partial text.
            exc.partial_interaction = None
        self.logger.warning("Gemini continuation interrupted; resume with interaction metadata.")
        return identifiers

    # ------------------------------------------------------------------ lifecycle

    @contextlib.asynccontextmanager
    async def _lifecycle(
        self, model: str, *, system_prompt: Optional[str], has_tools: bool
    ) -> AsyncIterator[Gemini4Call]:
        """Emit the before, after and failed client events around one public call."""
        call = Gemini4Call(model=model)
        trace = self._emit_before_call(
            client_name=self.client_name,
            model=model,
            temperature=None,
            system_prompt=system_prompt,
            has_tools=has_tools,
            parent_trace=None,
        )
        started = time.perf_counter()
        try:
            yield call
        except HumanInteractionInterrupt:
            call.finish_reason = "requires_action"
            await self._finish_call(trace, call, started)
            raise
        except BaseException as exc:
            self._attach_failure_usage(call, exc)
            await self._emit_failed_call_safe(trace, self.client_name, call.model, started, exc)
            raise
        else:
            await self._finish_call(trace, call, started)

    def _attach_failure_usage(self, call: Gemini4Call, exc: BaseException) -> None:
        """Leave the tokens a failed call already consumed on ``exc.usage``, priced like a completed call.

        An error raised with this call's usage (``_status_error``) keeps it. Any other error raised after a billed
        round, such as a cancellation or a provider error in a later round, gets it here, so a caller can still
        report what the failed call cost. An error that carries some other usage (a nested call's) is left alone.

        Args:
            call: The failed call, with the usage accumulated over its rounds.
            exc: The exception leaving the call.
        """
        usage = getattr(exc, "usage", None)
        if usage is None:
            if not (call.usage.prompt_tokens or call.usage.completion_tokens):
                return
            try:
                exc.usage = call.usage
            except (AttributeError, TypeError):  # an exception type that refuses new attributes
                return
            usage = call.usage
        if usage is not call.usage or usage.estimated_cost is not None:
            return
        if not (usage.prompt_tokens or usage.completion_tokens):
            return
        usage.estimated_cost = self._compute_call_cost(
            self.client_name,
            call.model,
            usage.prompt_tokens,
            usage.completion_tokens,
            cached_input_tokens=usage.cache_read_tokens,
            cache_creation_tokens=usage.cache_creation_tokens,
        )

    async def _finish_call(self, trace: Any, call: Gemini4Call, started: float) -> None:
        """Emit the success event and copy the computed cost onto the usage records."""
        duration_ms = (time.perf_counter() - started) * 1000
        cost = await self._emit_after_call(
            trace,
            client_name=self.client_name,
            model=call.model,
            duration_ms=duration_ms,
            input_tokens=call.usage.prompt_tokens,
            output_tokens=call.usage.completion_tokens,
            finish_reason=call.finish_reason,
            usage=call.usage,
        )
        if cost is not None:
            call.usage.estimated_cost = cost
        if (
            call.message is not None
            and (call.usage.prompt_tokens or call.usage.completion_tokens)
            and call.finish_reason in _COLLECTED_STATUSES
        ):
            self._remember_reported(call.message.metadata.get("interaction_id"))
        if call.message is not None:
            if cost is not None:
                call.message.usage.estimated_cost = cost
            if call.message.response_time is None:
                call.message.response_time = duration_ms / 1000

    @staticmethod
    def _apply_continuation(payload: Dict[str, Any], continuation_token: Optional[str]) -> None:
        """Turn a request into the resumption of a ``requires_continuation`` result.

        A stored interaction resumes from its id alone; an unstored one needs the original input again.

        Raises:
            ValueError: If a stored interaction is resumed without ``previous_interaction_id``.
        """
        if continuation_token is None:
            return
        if payload["store"]:
            if not payload.get("previous_interaction_id"):
                raise ValueError("continuation_token requires previous_interaction_id for a stored interaction")
            payload.pop("input")
        payload["continuation_token"] = continuation_token

    def _remember_reported(self, interaction_id: Optional[str]) -> None:
        """Note that an interaction's usage was reported, keeping a bounded history."""
        if not interaction_id:
            return
        self._reported_interactions[interaction_id] = None
        if len(self._reported_interactions) > _MAX_REPORTED_INTERACTIONS:
            del self._reported_interactions[next(iter(self._reported_interactions))]

    # ------------------------------------------------------------------ streaming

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

    async def _relay_stream(
        self, tools: Optional[Sequence[Any]], produce: Callable[[asyncio.Queue], Awaitable[None]]
    ) -> AsyncIterator[Any]:
        """Yield the items ``produce`` puts on a queue from its own task.

        The producer owns the request-tool ContextVar because generator finalization can occur in a
        different task than the consumer.
        """
        queue: asyncio.Queue = asyncio.Queue(maxsize=1)

        async def _run() -> None:
            token = self.bind_request_tools(tools)
            cancelled = False
            try:
                await produce(queue)
            except asyncio.CancelledError:
                cancelled = True
                raise
            except BaseException as exc:
                await queue.put(("error", exc))
            finally:
                self.reset_request_tools(token)
                if cancelled:
                    with contextlib.suppress(asyncio.QueueFull):
                        queue.put_nowait(("done", None))
                else:
                    await queue.put(("done", None))

        producer = asyncio.create_task(_run())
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

    async def _emit_text(self, queue: asyncio.Queue, text: str) -> None:
        """Release a streamed text chunk to the consumer after redaction."""
        await queue.put(("item", self._maybe_scrub(text, tool_name="gemini_client")))

    async def _consume_event(self, event: Any, call: Gemini4Call, state: StreamRound, queue: asyncio.Queue) -> bool:
        """Fold one stream event into the round state.

        Returns:
            Whether the interaction reached a final status.
        """
        parsed = gemini4_io.parse_sse_event(event)
        interaction = event.get("interaction") if isinstance(event, dict) else getattr(event, "interaction", None)
        if parsed.interaction_id is not None:
            state.interaction_id = parsed.interaction_id
        if parsed.usage is not None and parsed.event_type == "interaction.completed":
            # Only the event's own ids identify a repeat: ``state`` may hold the previous interaction's id.
            usage_key = parsed.interaction_id or parsed.event_id
            if not usage_key or usage_key not in call.counted_usage:
                call.usage += parsed.usage
                if usage_key:
                    call.counted_usage.add(usage_key)
        if parsed.text_delta:
            call.text.append(parsed.text_delta)
            state.text.append(parsed.text_delta)
            call.pending_text += parsed.text_delta
            # Secret patterns span words, so a redacting client releases complete lines only.
            boundary = call.pending_text.rfind("\n") + 1 if self.enable_redaction else len(call.pending_text)
            if boundary:
                safe_text, call.pending_text = call.pending_text[:boundary], call.pending_text[boundary:]
                await self._emit_text(queue, safe_text)
        if parsed.thought_delta:
            call.reasoning.append(parsed.thought_delta)
        if parsed.thought_signature:
            state.signatures.append(parsed.thought_signature)
        if parsed.media_delta:
            call.media.append(parsed.media_delta)
        for function_call in parsed.function_calls:
            index = function_call.get("index")
            key = f"{state.interaction_id or ''}:{index if index is not None else function_call.get('call_id')}"
            if "arguments_delta" in function_call:
                state.fragments.setdefault(key, []).append(str(function_call["arguments_delta"]))
            else:
                state.calls[key] = dict(function_call)
                state.order.append(key)
        if parsed.event_type == "error":
            message = parsed.error_message or "Gemini streaming interaction failed"
            raise InvokeError(str(self._maybe_scrub(message, tool_name="gemini_client")))
        if parsed.event_type != "interaction.completed":
            return False
        state.status = parsed.status
        state.interaction = interaction
        return state.status != "requires_continuation"

    @staticmethod
    def _completed_calls(state: StreamRound) -> List[Dict[str, Any]]:
        """Assemble the streamed argument fragments of each function call."""
        completed: List[Dict[str, Any]] = []
        for key in state.order:
            function_call = state.calls[key]
            fragments = state.fragments.get(key)
            if fragments:
                name = function_call.get("name", "")
                function_call["arguments"] = Gemini4RuntimeMixin._decode_json(
                    "".join(fragments), f"Gemini function call {name!r} has invalid streamed JSON arguments"
                )
            completed.append(function_call)
        return completed

    def _stream_replay_steps(self, state: StreamRound, calls: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Return the model steps of a streamed round, rebuilding them when the final event omits them."""
        steps = self._interaction_steps(state.interaction)
        if steps:
            return steps
        rebuilt: List[Dict[str, Any]] = [{"type": "thought", "signature": item} for item in state.signatures]
        if state.text:
            rebuilt.append({"type": "model_output", "content": [{"type": "text", "text": "".join(state.text)}]})
        rebuilt.extend(
            {
                "type": "function_call",
                "id": str(item.get("call_id", "")),
                "name": str(item.get("name", "")),
                "arguments": self._call_arguments(item),
            }
            for item in calls
        )
        return rebuilt

    async def _stream_rounds(
        self,
        call: Gemini4Call,
        client: Any,
        payload: Dict[str, Any],
        queue: asyncio.Queue,
        *,
        max_tokens: Optional[int],
        timeout: Optional[float],
        max_rounds: int,
        label: str,
        continuation_steps: Sequence[Dict[str, Any]] = (),
    ) -> StreamRound:
        """Stream a request and its function-call rounds, returning the final round."""
        replay = self._initial_replay(payload.get("input", []), continuation_steps)
        accumulated_steps: List[Dict[str, Any]] = list(continuation_steps)
        tool_round = 0
        while True:
            state = StreamRound(interaction_id=payload.get("previous_interaction_id"))
            try:
                sdk_stream = await self._create_interaction(
                    call,
                    client,
                    payload,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    allow_fallback=tool_round == 0,
                    stream=True,
                )
                async with self._closing_stream(sdk_stream):
                    async for event in sdk_stream:
                        if await self._consume_event(event, call, state, queue):
                            break
            except genai_errors.ContinuationInterruptedError as exc:
                partial = getattr(exc, "partial_interaction", None)
                if getattr(partial, "id", None) not in call.counted_usage:
                    call.usage += gemini4_io.extract_interaction_outputs(partial)[4]
                partial_steps = self._interaction_steps(partial) or self._stream_replay_steps(state, ())
                call.continuation_steps = [*accumulated_steps, *partial_steps]
                self._set_interrupt_state(
                    exc,
                    partial_text="".join(call.text),
                    usage=call.usage,
                    continuation_steps=call.continuation_steps,
                )
                raise

            # The SDK does not continue agent requests itself, whatever the request flag says.
            continuation = payload.get("automatic_continuation") and "agent" not in payload
            if state.status is None or (state.status == "requires_continuation" and continuation):
                raise InvokeError(f"Gemini {label} ended without a final status")
            if state.status in self._FAILED_STATUSES or state.status in _UNFINISHED_STATUSES:
                raise self._status_error(f"Gemini {label} ended with status {state.status!r}", call.usage)
            call.finish_reason = state.status
            function_calls = self._completed_calls(state)
            if state.status == "requires_continuation":
                call.continuation_steps = [*accumulated_steps, *self._stream_replay_steps(state, function_calls)]
                break
            if not function_calls or not payload.get("tools") or state.status == "incomplete":
                break
            if tool_round >= max_rounds:
                raise self._status_error(f"Gemini tool loop exceeded {max_rounds} iterations", call.usage)
            if state.interaction_id is None and payload.get("store"):
                raise InvokeError("Gemini tool call did not provide an interaction id")
            round_steps = self._stream_replay_steps(state, function_calls) if not payload.get("store") else []
            if not payload.get("store"):
                replay.extend(round_steps)
            payload = self._pin_agent_environment(payload, state.interaction)
            results: List[Dict[str, Any]] = []
            await self._execute_calls(
                call,
                function_calls,
                payload=payload,
                interaction_id=state.interaction_id,
                results=results,
                replay=replay,
                stop_tools=set(),
            )
            if not payload.get("store"):
                accumulated_steps.extend(round_steps)
                accumulated_steps.extend(results)
            payload = self._follow_up_payload(
                payload, results=results, interaction_id=state.interaction_id, replay=replay, stop_requested=False
            )
            tool_round += 1

        if call.pending_text:
            await self._emit_text(queue, call.pending_text)
            call.pending_text = ""
        return state

    def _stream_media(self, call: Gemini4Call, state: StreamRound) -> List[Dict[str, Any]]:
        """Return media received as deltas plus any carried only by the final event."""
        final_media = gemini4_io.extract_interaction_outputs(state.interaction or {})[3]
        return [*call.media, *(item for item in final_media if item not in call.media)]
