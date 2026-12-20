"""OpenAI-compatible wire protocol base client.

``OpenAIBaseClient`` carries the OpenAI chat-completions wire protocol
(request/response shaping, tool-calling loop, streaming, structured output)
with **no** OpenAI-the-provider defaults. It declares no model attribute
values — ``_default_model``/``_fallback_model``/``_lightweight_model`` stay
``None`` (inherited from :class:`~parrot.clients.base.AbstractClient`) so the
invoke chain falls back to ``self.model`` instead of silently sending an
OpenAI-only model id to a non-OpenAI endpoint.

This module MUST NOT contain any OpenAI-specific model-id literal — that is
OpenAI-the-provider knowledge and belongs exclusively in
:mod:`parrot.clients.openai`.

See ``sdd/specs/openai-compatible-clients.spec.md`` (FEAT-438) §3 Module 1.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import io
import json
import mimetypes
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence
from datamodel.parsers.json import json_decoder
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_random,
)

from ..exceptions import InvokeError
from ..core.exceptions import BudgetAccountingError, BudgetError, BudgetExhausted
from ..models import (
    AIMessage,
    AIMessageFactory,
    CompletionUsage,
    StructuredOutputConfig,
    ToolCall,
)
from ..models.responses import InvokeResult
from ..tools.manager import ToolFormat
from ..utils.http_logging import quiet_http_loggers
from ..memory.render import HistoryMessage

# FEAT-524: ids are no longer ask() parameters; response metadata reads them
# from the per-call ContextVars BaseBot binds (FEAT-228).
from parrot.observability.context import current_session_id, current_user_id
from .base import request_scoped_tools, AbstractClient
from .budget_scope import current_budget_scope, TOKEN_BUDGET_STATE_KEY

# The OpenAI SDK speaks httpx2/httpcore2, which trace every request phase at
# DEBUG. Quieted here — the base of EVERY OpenAI-protocol client — so Bedrock
# Mantle, OpenRouter, Moonshot, Nvidia, vLLM and LocalLLM are covered, not
# just parrot.clients.openai. See parrot.utils.http_logging for the name split.
quiet_http_loggers()

# FEAT-550: per-call attempt context set by the public loops (TASK-3143) and read by _chat_completion.
_BUDGET_CALL_CTX: ContextVar[dict[str, Any] | None] = ContextVar("parrot_openai_budget_call", default=None)

#: Instruction appended for the tools-disabled round-limit synthesis turn.
ROUND_LIMIT_INSTRUCTION: str = "Answer from the information already available. Do not request tools."

if TYPE_CHECKING:
    from PIL import Image


class OpenAIBaseClient(AbstractClient):
    """OpenAI-compatible wire protocol; carries NO OpenAI-provider defaults.

    Subclasses that speak the OpenAI chat-completions wire protocol under a
    provider-specific label (Bedrock Mantle, OpenRouter, Moonshot, Nvidia,
    LocalLLM/vLLM, and — in Phase 2 — Groq/Zai via their native SDKs) should
    inherit from this class instead of :class:`~parrot.clients.openai.OpenAIClient`
    directly, so they never inherit OpenAI-the-provider defaults (OpenAI-only
    model ids, Responses-API routing, Sora, etc.).
    """

    # Per-call ``tools=`` are bound by @request_scoped_tools, never registered.
    supports_enforced_request_tools: bool = True

    #: Per-client default number of tool rounds. ``None`` preserves the
    #: unbounded behavior of OpenAI-compatible clients that do not opt in.
    max_iterations: int | None = None

    tool_format: ToolFormat = ToolFormat.OPENAI
    # Intentionally NO _default_model / _fallback_model / _lightweight_model
    # values here — they stay None (AbstractClient defaults) so the invoke
    # chain (base.py:_resolve_invoke_model) falls through to self.model.

    # SDK request timeout (seconds) used when the caller passes no ``timeout``.
    # Subclasses override this when their endpoint routinely takes longer than
    # a normal chat completion — reasoning models are the motivating case: a
    # single measured NIM reasoning request took 96.8s against this base's 60s
    # default, so every such call failed with ``APITimeoutError`` even though
    # the endpoint was healthy and would have answered.
    _default_timeout: float = 60.0

    # FEAT-550: providers that honour question budgets supply an adapter factory; None keeps
    # the shared hooks inert (OpenAI-compatible siblings stay uncovered — spec §1 non-goals).
    budget_adapter_factory: Callable[[], Any] | None = None

    # FEAT-770: wire-parameter quirks, applied by ``_adapt_completion_params``
    # inside the ``_chat_completion`` funnel. Both are inert by default, so
    # endpoints whose acceptance of the newer key is unverified keep sending
    # exactly what they send today; ``OpenAIClient`` opts in.
    #: Send ``max_completion_tokens`` instead of ``max_tokens``.
    _uses_max_completion_tokens: bool = False
    #: Lower-cased model-id prefixes whose provider rejects a non-default
    #: ``temperature``; for these, ``temperature`` is dropped from the request.
    _fixed_temperature_prefixes: tuple[str, ...] = ()

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        **kwargs,
    ):
        """Initialize the OpenAI-compatible wire client.

        Args:
            api_key: Bearer token for the target endpoint. Providers supply
                their own environment-variable default in their own
                ``__init__`` — this base does not read any env var.
            base_url: Base URL of the OpenAI-compatible endpoint. Providers
                supply their own default in their own ``__init__``.
            **kwargs: Forwarded to :class:`~parrot.clients.base.AbstractClient`.
                May include ``model`` (normalized via :meth:`_normalize_model`
                before being forwarded) and ``timeout`` (SDK request timeout,
                defaulting to this class's :attr:`_default_timeout`, which
                subclasses raise for slower endpoints). ``max_iterations``
                overrides the subclass default when it is not ``None``.
        """
        self.api_key = api_key
        self.base_url = base_url
        self.base_headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        self._timeout = kwargs.pop("timeout", self._default_timeout)
        max_iterations = kwargs.pop("max_iterations", None)
        if max_iterations is not None:
            self.max_iterations = self._resolve_max_iterations(max_iterations)
        if "model" in kwargs:
            kwargs["model"] = self._normalize_model(kwargs["model"])
        super().__init__(**kwargs)

    def _resolve_max_iterations(self, max_iterations: int | None) -> int | None:
        """Resolve and validate the tool-round limit for one call.

        Args:
            max_iterations: Per-call override, or ``None`` to use the client
                instance/class default.

        Returns:
            A positive tool-round limit, or ``None`` for an unbounded loop.

        Raises:
            ValueError: If the resolved value is not ``None`` or a positive,
                non-boolean integer.
        """
        resolved = self.max_iterations if max_iterations is None else max_iterations
        if resolved is not None and (isinstance(resolved, bool) or not isinstance(resolved, int) or resolved < 1):
            raise ValueError("max_iterations must be None or a positive integer")
        return resolved

    @staticmethod
    def _round_limit_request(messages: list[dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]:
        """Append the final-answer instruction and disable configured tools.

        Args:
            messages: Mutable, protocol-valid OpenAI conversation history.
            args: Completion arguments to copy.

        Returns:
            A shallow copy of ``args`` with ``tool_choice='none'`` when tools
            are configured. The input mapping is never mutated.
        """
        messages.append({"role": "user", "content": ROUND_LIMIT_INSTRUCTION})
        selected_args = args.copy()
        if "tools" in selected_args:
            selected_args["tool_choice"] = "none"
        return selected_args

    async def get_client(self) -> Any:
        """Build the default OpenAI-SDK-shaped async client.

        Lazily imports ``openai.AsyncOpenAI`` so the SDK is only required
        when an OpenAI-compatible client is actually instantiated. Subclasses
        that wrap a native SDK (Groq, Zai) override this hook.

        Returns:
            An ``AsyncOpenAI`` instance configured with this client's
            ``api_key``/``base_url``/timeout.

        Raises:
            ImportError: If the ``openai`` package is not installed.
        """
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise ImportError(
                "OpenAIBaseClient requires the 'openai' SDK. " "Install with: pip install ai-parrot[openai]"
            ) from exc
        return AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self._timeout,
        )

    def _normalize_model(self, model: Any) -> str:
        """Coerce *model* to ``str``. Identity — no deprecation logic.

        The base carries no knowledge of any provider's model catalog or
        deprecation schedule; :class:`~parrot.clients.openai.OpenAIClient`
        overrides this with OpenAI-specific alias/deprecation handling.

        Args:
            model: A model id string, or an ``Enum`` whose ``.value`` is the
                model id.

        Returns:
            The model id as a plain string.
        """
        return model.value if hasattr(model, "value") else model

    def _resolve_model(self, model: Any | None) -> str:
        """Resolve the model for a call: explicit > configured > class default.

        Args:
            model: Explicit per-call model, or ``None`` to use the configured
                one.

        Returns:
            The resolved model id.

        Raises:
            ValueError: If the resolution chain yields no model at all — the
                base never sends ``model=None`` on the wire.
        """
        resolved = model or self.model or self.default_model
        if not resolved:
            raise ValueError(f"no model configured for {self.__class__.__name__}")
        return self._normalize_model(resolved)

    def _is_responses_model(self, model_str: str) -> bool:
        """Return whether *model_str* must be routed via the Responses API.

        Always ``False`` in the base — Responses-API routing is
        OpenAI-the-provider behavior owned by
        :class:`~parrot.clients.openai.OpenAIClient`.

        Args:
            model_str: The resolved model id.

        Returns:
            ``False``.
        """
        return False

    @staticmethod
    def _with_extra_body(payload: dict[str, Any], extra_body: dict[str, Any]) -> dict[str, Any]:
        """Merge *extra_body* into *payload*'s ``extra_body`` key.

        Args:
            payload: The request payload dict.
            extra_body: Additional provider-specific keys to merge into the
                payload's ``extra_body``.

        Returns:
            A new dict with ``extra_body`` merged in (existing values win
            over *extra_body* on key collision).
        """
        merged = dict(payload)
        existing_raw = merged.pop("extra_body", None)
        existing = (dict(existing_raw) if isinstance(existing_raw, dict) else {}) | extra_body
        if existing:
            merged["extra_body"] = existing
        return merged

    def _adapt_completion_params(self, model: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        """Return a copy of ``kwargs`` rewritten for the quirks of ``model``.

        OpenAI reasoning models (the GPT-5 family, o-series) reject ``max_tokens``
        and any non-default ``temperature`` with a 400. Driven by the class
        attributes ``_uses_max_completion_tokens`` and
        ``_fixed_temperature_prefixes``, both inert by default (FEAT-770).
        The input dict is never mutated: callers reuse it for fallback
        retries and tool rounds.

        Args:
            model: The resolved model id being called.
            kwargs: The chat-completions request kwargs assembled by the caller.

        Returns:
            A new kwargs dict, adapted for ``model``.
        """
        adapted = dict(kwargs)
        if self._uses_max_completion_tokens and "max_tokens" in adapted:
            cap = adapted.pop("max_tokens")
            if cap is not None:
                adapted.setdefault("max_completion_tokens", cap)
        if self._fixed_temperature_prefixes and "temperature" in adapted:
            model_id = (model or "").lower()
            if model_id.startswith(self._fixed_temperature_prefixes):
                dropped = adapted.pop("temperature")
                self.logger.debug(
                    "Model %s only supports its default temperature; dropping temperature=%s",
                    model,
                    dropped,
                )
        return adapted

    def _retry_strategy(self) -> tuple[Any, Any]:
        """Return tenacity ``(stop, wait)``.

        No policy: ``(stop_after_attempt(3), wait_exponential(multiplier=1, min=2, max=10))`` — today's values.
        With a policy: ``stop_after_attempt(max_attempts)`` and
        ``wait_exponential(multiplier=base_delay, exp_base=backoff_factor, max=max_delay)``,
        plus ``wait_random(0, base_delay)`` when ``jitter``.
        """
        policy = self.retry_policy
        if policy is None:
            return stop_after_attempt(3), wait_exponential(multiplier=1, min=2, max=10)
        wait = wait_exponential(multiplier=policy.base_delay, exp_base=policy.backoff_factor, max=policy.max_delay)
        if policy.jitter:
            wait = wait + wait_random(0, policy.base_delay)
        return stop_after_attempt(policy.max_attempts), wait

    async def _chat_completion(
        self, model: str, messages: Any, use_tools: bool = False, stream: bool = False, **kwargs
    ) -> Any:
        """Call ``chat.completions.create``/``.parse`` with retry.

        The tenacity-wrapped **single completion funnel** (FEAT-438 G3):
        ``ask()``, ``resume()``, ``ask_stream()``, and ``invoke()`` all route
        every wire call through this one method, so a subclass override
        (Moonshot's thinking params, Nvidia's rate limiter) applies
        everywhere instead of only to ``ask()`` — closing the bypass wart
        documented in moonshot.py's ``ask_stream``/``invoke`` docstrings
        pre-FEAT-438. The retry policy and dispatch logic are generic to any
        OpenAI-SDK-shaped ``self.client``.

        Args:
            model: The resolved model id.
            messages: The chat-completions message list.
            use_tools: If ``True``, always use ``.create`` (tool-calling
                responses, and any call that must not use the SDK's
                ``.parse()`` shortcut, cannot use ``.parse``). If ``False``,
                prefer ``.parse`` when the SDK exposes it (structured
                output), falling back to ``.create``.
            stream: If ``True``, forwarded to the SDK call as ``stream=True``
                — the funnel seam ``ask_stream()`` routes through (FEAT-438
                Module 2 second half). Overrides may inspect this kwarg to
                special-case streaming.
            **kwargs: Additional OpenAI chat-completions request kwargs
                (``tools``, ``tool_choice``, ``max_tokens``, ``temperature``,
                ``response_format``, etc.).

        Returns:
            The raw SDK response object (or, when ``stream=True``, the SDK's
            async stream object).
        """
        kwargs = self._adapt_completion_params(model, kwargs)
        _scope = current_budget_scope()
        if _scope is not None and self.budget_adapter_factory is not None:
            return await self._chat_completion_budgeted(
                _scope, model=model, messages=messages, use_tools=use_tools, stream=stream, **kwargs
            )

        from openai import APIConnectionError, APIError, RateLimitError

        stop, wait = self._retry_strategy()
        retry_policy = AsyncRetrying(
            retry=retry_if_exception_type((APIConnectionError, RateLimitError, APIError)),
            wait=wait,
            stop=stop,
            reraise=True,
        )
        sdk = self.client if self.retry_policy is None else self.client.with_options(max_retries=0)
        if use_tools:
            method = sdk.chat.completions.create
        else:
            method = getattr(sdk.chat.completions, "parse", sdk.chat.completions.create)
        if stream:
            kwargs["stream"] = True
        async for attempt in retry_policy:
            with attempt:
                return await method(model=model, messages=messages, **kwargs)

    async def _finalize_budgeted_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model_str: str,
        args: dict[str, Any],
        all_tool_calls: list[ToolCall],
        pending_tool_calls: list[dict[str, Any]],
        partial_text: str,
        stream: bool,
    ) -> Any:
        """Owner-only, one tools-disabled Chat Completions attempt inside A_final (spec §2.3); raises BudgetExhausted otherwise."""
        scope = current_budget_scope()
        if scope is None or not scope.is_root:
            raise BudgetExhausted("child scope exhausted", report={"partial_text": partial_text})
        ctx = (_BUDGET_CALL_CTX.get() or {})
        if not scope.owner_designated:
            scope.designate_owner(ctx.get("call_id") or str(uuid.uuid4()))
        if not await scope.ledger.claim_finalization(scope.owner_call_id):
            raise BudgetExhausted(
                "finalization already claimed or in-flight",
                operation_id=scope.ledger.operation_id,
                report={**(await scope.ledger.report()).model_dump(), "partial_text": partial_text},
            )
        adapter = self.budget_adapter_factory()
        frame = {
            "payload": {"model": model_str, "messages": messages, **args},
            "completed_tool_calls": [tc.model_dump() for tc in all_tool_calls if tc.error is None],
            "pending_tool_calls": pending_tool_calls,
            "answer_text": partial_text,
        }
        final_payload = adapter.prepare_finalization(frame)
        final_args = {k: v for k, v in args.items() if k not in ("tools", "tool_choice")}
        token = _BUDGET_CALL_CTX.set({**ctx, "phase": "final", "single_attempt": True})
        try:
            return await self._chat_completion(
                model=model_str, messages=final_payload["messages"], use_tools=False, stream=stream, **final_args
            )
        except BudgetExhausted as bx:
            # Merge partial_text even when the denial came from the final
            # reserve() itself (spec §2.3 "propagated in BudgetExhausted.report").
            bx.report = {**(bx.report or {}), "partial_text": partial_text}
            raise
        except Exception as exc:
            raise BudgetExhausted(f"finalization failed: {exc}", report={"partial_text": partial_text}) from exc
        finally:
            _BUDGET_CALL_CTX.reset(token)

    async def _chat_completion_budgeted(
        self, scope: Any, *, model: str, messages: Any, use_tools: bool, stream: bool, **kwargs
    ) -> Any:
        """Budgeted funnel: reserve per physical attempt on a no-retry SDK view, settle from usage (FEAT-550 §2.2/§2.4)."""
        from openai import APIConnectionError, APIError, RateLimitError

        adapter = self.budget_adapter_factory()
        ctx = (_BUDGET_CALL_CTX.get() or {})
        call_id, round_no, phase = (
            ctx.get("call_id") or str(uuid.uuid4()),
            ctx.get("round_number", 1),
            ctx.get("phase", "work"),
        )
        cap_key = "max_completion_tokens" if "max_completion_tokens" in kwargs else "max_tokens"
        max_out = kwargs.get(cap_key) or self._resolve_max_tokens(None)
        # Enforcement reserves per PHYSICAL request, so it must see every one:
        # `max_retries=0` hands the SDK's retries up to the tenacity loop above.
        # Observation cannot deny anything, so that exactness buys nothing and
        # would cost the run its retry budget — the ordinary funnel allows up to
        # 3 tenacity x 3 SDK attempts (openai_base.py:273, SDK
        # DEFAULT_MAX_RETRIES=2), the no-retry view only 3. A provider that
        # recovers on the 4th physical request would then succeed uninstrumented
        # and fail instrumented (spec §10 R2). In observe mode one reservation
        # may therefore cover several physical requests; that is intended —
        # failed requests are not billed and report no usage.
        view = (
            self.client
            if scope.policy.enforcement == "observe"
            else self.client.with_options(
                max_retries=0
            )  # request-local; shares transport, never closed here (spec §2.4)
        )
        # `.parse()` (installed openai SDK 3.3.1) has no `stream` parameter at
        # all — a streaming call (e.g. `_finalize_budgeted_chat(..., stream=True)`,
        # which always dispatches with `use_tools=False`) must always use
        # `.create()` regardless of `use_tools`, or the SDK call raises
        # TypeError before ever reaching the wire (code-reviewer finding,
        # FEAT-550 wrap-up).
        method = (
            view.chat.completions.create
            if (use_tools or stream)
            else getattr(view.chat.completions, "parse", view.chat.completions.create)
        )
        if stream:
            kwargs["stream"] = True
            kwargs.setdefault("stream_options", {"include_usage": True})
        stop, wait = self._retry_strategy()
        stop_strategy = stop_after_attempt(1) if ctx.get("single_attempt") else stop
        retry_policy = AsyncRetrying(
            retry=retry_if_exception_type((APIConnectionError, RateLimitError, APIError)),
            wait=wait,
            stop=stop_strategy,
            reraise=True,
        )
        attempt_no = 0
        async for attempt in retry_policy:
            with attempt:
                attempt_no += 1
                body = {"model": model, "messages": messages, **kwargs}
                estimate = await adapter.count_input(
                    body, route="chat_completions", mode=scope.policy.budget_mode, endpoint=str(self.base_url or "")
                )
                reservation = await scope.ledger.reserve(
                    estimate,
                    max_output_tokens=max_out,
                    min_output_tokens=1,
                    call_id=call_id,
                    round_number=round_no,
                    attempt_number=attempt_no,
                    phase=phase,
                )
                kwargs[cap_key] = reservation.output_cap
                try:
                    response = await method(model=model, messages=messages, **kwargs)
                except Exception:
                    await scope.ledger.mark_uncertain(reservation.reservation_id, "dispatch_failed")
                    raise
                if stream:
                    return self._budgeted_stream(response, reservation, scope.ledger, adapter)
                # Settle from usage
                usage = getattr(response, "usage", None)
                if usage is not None:
                    try:
                        settled_usage = adapter.normalize_usage(usage, route="chat_completions")
                        await scope.ledger.settle(reservation.reservation_id, settled_usage)
                    except BudgetAccountingError:
                        await scope.ledger.mark_uncertain(reservation.reservation_id, "missing_usage")
                else:
                    await scope.ledger.mark_uncertain(reservation.reservation_id, "missing_usage")
                return response

    async def _budgeted_stream(self, inner: Any, reservation: Any, ledger: Any, adapter: Any):
        """Yield chunks; settle once at the terminal usage snapshot; uncertain if it never arrives (spec §2.4)."""
        settled = False
        try:
            async for chunk in inner:
                usage = getattr(chunk, "usage", None)
                if usage is not None and not settled:
                    try:
                        settled_usage = adapter.normalize_usage(usage, route="chat_completions")
                        await ledger.settle(reservation.reservation_id, settled_usage)
                        settled = True
                    except BudgetAccountingError:
                        await ledger.mark_uncertain(reservation.reservation_id, "missing_usage")
                yield chunk
        finally:
            if not settled:
                await ledger.mark_uncertain(reservation.reservation_id, "missing_terminal_usage")

    @staticmethod
    def _extract_completion_usage(response_obj: Any) -> tuple:
        """Extract ``(CompletionUsage, raw_usage_dict)`` from an SDK response.

        Both the Chat Completions and Responses API SDK response shapes
        expose ``.usage`` the same way (FEAT-397).

        Args:
            response_obj: A raw SDK response with an optional ``.usage``.

        Returns:
            A 2-tuple ``(CompletionUsage | None, dict | None)``.
        """
        usage_obj = getattr(response_obj, "usage", None)
        if not usage_obj:
            return None, None
        per_round = CompletionUsage.from_openai(usage_obj)
        raw = None
        if hasattr(usage_obj, "model_dump"):
            try:
                raw = usage_obj.model_dump()
            except Exception:  # noqa: BLE001 pylint: disable=broad-except
                raw = None
        elif isinstance(usage_obj, dict):
            raw = usage_obj
        return per_round, raw

    async def _run_tool_call_loop(
        self,
        *,
        result: Any,
        response: Any,
        messages: list[dict[str, Any]],
        model_str: str,
        use_tools: bool,
        args: dict[str, Any],
        call_completion: Callable | None = None,
        session_id: str | None = None,
        lazy_loading: bool = False,
        active_tool_names: set | None = None,
        track_usage: bool = False,
        initial_duration_ms: float = 0.0,
        on_round: Callable | None = None,
        record_malformed_tool_calls: bool = True,
        default_tool_name: str | None = None,
        max_iterations: int | None = None,
    ) -> tuple:
        """Run the shared, optionally bounded tool loop for ``ask()``/``resume()``.

        Replaces the two inline, duplicated while-loops that previously
        lived in :class:`~parrot.clients.openai.OpenAIClient`'s ``ask()``
        (gpt.py:947-1143) and ``resume()`` (gpt.py:1190-1257): executes any
        pending tool calls on *result*, appends the assistant/tool messages,
        re-invokes *call_completion* for the next round, and repeats until
        the model responds with no further tool calls.

        The two original loops differed subtly on two corner cases —
        ``resume()`` never recorded a :class:`ToolCall` for malformed tool
        arguments and used a ``"unknown"`` fallback tool name, while
        ``ask()`` recorded the error and required ``tool_call.function.name``
        to exist. ``record_malformed_tool_calls``/``default_tool_name``
        preserve that distinction exactly (see the FEAT-438 TASK-2297
        Completion Note).

        Args:
            result: The initial ``response.choices[0].message`` to inspect
                for ``tool_calls``.
            response: The initial full SDK response object (used for usage
                extraction when ``track_usage`` is ``True``).
            messages: The mutable conversation message list; each round's
                assistant/tool messages are appended to it in place.
            model_str: The resolved model id passed to *call_completion*.
            use_tools: Forwarded to *call_completion* as ``use_tools``.
            args: Extra kwargs forwarded to *call_completion* each round
                (``tools``, ``tool_choice``, ``response_format``, etc.). May
                be mutated in place — lazy-tool re-preparation rewrites
                ``args["tools"]``.
            call_completion: Async callable ``(model, messages, use_tools,
                **kwargs) -> response`` used to fetch the next round's
                response. Defaults to :meth:`_chat_completion`.
            session_id: Attached to a re-raised ``HumanInteractionInterrupt``
                for resumability.
            lazy_loading: If ``True``, re-prepares tools via
                ``self._prepare_tools(filter_names=...)`` whenever a
                ``search_tools`` call surfaces new tool names.
            active_tool_names: Mutable set of currently active tool names,
                consulted/updated only when ``lazy_loading`` is ``True``.
            track_usage: If ``True``, accumulate per-round
                :class:`CompletionUsage` across rounds.
            initial_duration_ms: Wall-clock duration (ms) of the call that
                produced *response*/*result*, measured by the caller before
                entering the loop — becomes round 1's ``duration_ms``.
            on_round: Optional callable ``(round_number, usage, raw_usage,
                tool_names, duration_ms)`` invoked once per tool-execution
                round (used for ``ClientRoundEvent`` emission). ``None``
                skips round reporting entirely (``resume()`` never reports).
            record_malformed_tool_calls: If ``True`` (``ask()`` semantics), a
                malformed tool-call (bad JSON args) is still recorded as a
                :class:`ToolCall` with an ``_error`` argument. If ``False``
                (``resume()`` semantics), it is dropped from the returned
                list entirely.
            default_tool_name: If not ``None``, resolve the tool name via
                ``getattr(tool_call.function, "name", default_tool_name)``
                (``resume()`` semantics: ``"unknown"``); if ``None``, use
                ``tool_call.function.name`` directly (``ask()`` semantics).
            max_iterations: Per-call tool-round limit, or ``None`` to use the
                client default. A resolved ``None`` leaves the loop unbounded.

        Returns:
            A 5-tuple ``(result, response, all_tool_calls, accumulated_usage,
            round_number)``: the terminal assistant message, the final full
            SDK response, the list of
            executed :class:`ToolCall` objects across all rounds, the
            accumulated :class:`CompletionUsage` (``None`` when
            ``track_usage`` is ``False`` or no usage was ever reported), and
            the 1-indexed number of completion rounds observed.
        """
        resolved_max_iterations = self._resolve_max_iterations(max_iterations)
        if call_completion is None:
            call_completion = self._chat_completion
        if active_tool_names is None:
            active_tool_names = set()

        all_tool_calls: list[ToolCall] = []
        round_number = 1
        round_duration_ms = initial_duration_ms
        accumulated_usage: CompletionUsage | None = None
        round_usage: CompletionUsage | None = None
        round_raw_usage: dict | None = None
        executed_tool_rounds = 0

        if track_usage:
            round_usage, round_raw_usage = self._extract_completion_usage(response)
            if round_usage is not None:
                accumulated_usage = round_usage

        while getattr(result, "tool_calls", None):
            terminal_request = resolved_max_iterations is not None and executed_tool_rounds == resolved_max_iterations
            selected_args = args
            if terminal_request:
                self.logger.warning(
                    "Tool round limit %s reached; requesting a final answer without tools",
                    resolved_max_iterations,
                )
                selected_args = self._round_limit_request(messages, args)

            round_tool_names: list[str] = []
            if not terminal_request:
                messages.append(
                    {
                        "role": "assistant",
                        "content": result.content,
                        "tool_calls": [
                            (
                                tc.model_dump()
                                if hasattr(tc, "model_dump")
                                else {
                                    "id": tc.id,
                                    "function": {
                                        "name": getattr(tc.function, "name", None),
                                        "arguments": getattr(tc.function, "arguments", "{}"),
                                    },
                                }
                            )
                            for tc in result.tool_calls
                        ],
                    }
                )

            found_new_tools = False

            for tool_call in () if terminal_request else result.tool_calls:
                if default_tool_name is not None:
                    tool_name = getattr(tool_call.function, "name", default_tool_name)
                else:
                    tool_name = tool_call.function.name
                try:
                    try:
                        tool_args = self._json.loads(tool_call.function.arguments)
                    except json.JSONDecodeError:
                        tool_args = json_decoder(tool_call.function.arguments)

                    tc = ToolCall(id=getattr(tool_call, "id", ""), name=tool_name, arguments=tool_args)

                    try:
                        start_time = time.time()
                        tool_result = await self._execute_tool(tool_name, tool_args)
                        execution_time = time.time() - start_time

                        if lazy_loading and tool_name == "search_tools":
                            new_tools = self._check_new_tools(tool_name, str(tool_result))
                            if new_tools:
                                for nt in new_tools:
                                    if nt not in active_tool_names:
                                        active_tool_names.add(nt)
                                        found_new_tools = True

                        tc.result = tool_result
                        tc.execution_time = execution_time

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": getattr(tool_call, "id", ""),
                                "name": tool_name,
                                "content": str(tool_result),
                            }
                        )
                    except Exception as e:
                        from parrot.core.exceptions import HumanInteractionInterrupt
                        from parrot.human.journal import HitlAuditUnavailable

                        if isinstance(e, HitlAuditUnavailable):
                            raise

                        if isinstance(e, HumanInteractionInterrupt):
                            e.session_id = session_id
                            e.messages = messages.copy()
                            e.tool_call_id = getattr(tool_call, "id", "")
                            e.agent_name = model_str
                            _scope = current_budget_scope()
                            if _scope is not None:
                                e.state = {
                                    **(getattr(e, "state", None) or {}),
                                    TOKEN_BUDGET_STATE_KEY: await _scope.registry.suspend(_scope),
                                }
                            raise

                        elif isinstance(e, BudgetError):
                            # FEAT-550 §3 M3: budget control from a tool's own
                            # inner budgeted call must propagate to the owner —
                            # never converted into a tool result (code-reviewer
                            # finding, FEAT-550 wrap-up).
                            raise
                        tc.error = str(e)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": getattr(tool_call, "id", ""),
                                "name": tool_name,
                                "content": str(e),
                            }
                        )

                    all_tool_calls.append(tc)
                    round_tool_names.append(tool_name)

                except Exception as e:  # noqa: BLE001 — malformed tool-call args, must not crash the loop
                    if record_malformed_tool_calls:
                        all_tool_calls.append(
                            ToolCall(
                                id=getattr(tool_call, "id", ""),
                                name=tool_name,
                                arguments={"_error": f"malformed tool args: {e}"},
                            )
                        )
                        round_tool_names.append(tool_name)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": getattr(tool_call, "id", ""),
                            "name": tool_name,
                            "content": f"Error decoding arguments: {e}",
                        }
                    )

            if lazy_loading and found_new_tools:
                args["tools"] = self._prepare_tools(filter_names=list(active_tool_names))

            if on_round is not None and not terminal_request:
                on_round(round_number, round_usage, round_raw_usage, round_tool_names, round_duration_ms)

            if not terminal_request:
                executed_tool_rounds += 1

            round_t0 = time.perf_counter()
            _BUDGET_CALL_CTX.set({**(_BUDGET_CALL_CTX.get() or {}), "round_number": round_number + 1, "phase": "work"})
            try:
                response = await call_completion(
                    model=model_str,
                    messages=messages,
                    use_tools=use_tools,
                    **selected_args,
                )
            except BudgetExhausted:
                # Finalization owns the final-answer instruction: drop the round-limit one this request
                # appended, so the final request carries the sentence once (FEAT-1051 P5).
                if (
                    terminal_request
                    and messages
                    and messages[-1] == {"role": "user", "content": ROUND_LIMIT_INSTRUCTION}
                ):
                    messages.pop()
                # Collect partial text from messages
                partial_text = ""
                for msg in messages:
                    if msg.get("role") == "assistant" and msg.get("content"):
                        partial_text += msg.get("content", "")
                response = await self._finalize_budgeted_chat(
                    messages,
                    model_str=model_str,
                    args=selected_args,
                    all_tool_calls=all_tool_calls,
                    pending_tool_calls=[],
                    partial_text=partial_text,
                    stream=False,
                )
                _BUDGET_CALL_CTX.set({**(_BUDGET_CALL_CTX.get() or {}), "forced": True})
                result = response.choices[0].message
                round_number += 1
                round_duration_ms = (time.perf_counter() - round_t0) * 1000
                # The final tools-disabled attempt is never executed even if the
                # provider still returned tool_calls (spec §2.3 table row 3) — flag
                # the answer as incomplete since intended tool work never ran.
                _bq_scope = current_budget_scope()
                if _bq_scope is not None and getattr(result, "tool_calls", None):
                    await _bq_scope.ledger.set_answer_complete(False)
                break
            round_number += 1
            round_duration_ms = (time.perf_counter() - round_t0) * 1000

            if track_usage:
                round_usage, round_raw_usage = self._extract_completion_usage(response)
                if round_usage is not None:
                    accumulated_usage = round_usage if accumulated_usage is None else accumulated_usage + round_usage

            result = response.choices[0].message

            if terminal_request:
                _bq_scope = current_budget_scope()
                if _bq_scope is not None and getattr(result, "tool_calls", None):
                    await _bq_scope.ledger.set_answer_complete(False)
                break

        return result, response, all_tool_calls, accumulated_usage, round_number

    @request_scoped_tools
    async def ask(
        self,
        prompt: str,
        model: Any | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        files: list[str | Path] | None = None,
        system_prompt: str | None = None,
        history: Sequence[HistoryMessage] | None = None,
        structured_output: type | StructuredOutputConfig | None = None,
        tools: list[dict[str, Any]] | None = None,
        use_tools: bool | None = None,
        lazy_loading: bool = False,
        max_iterations: int | None = None,
    ) -> AIMessage:
        """Ask the OpenAI-compatible endpoint a question with optional conversation memory.

        Generic chat-completions implementation shared by every
        ``OpenAIBaseClient`` subclass that speaks the plain OpenAI wire
        protocol. Subclasses needing Responses-API routing, deep-research
        dispatch, or other OpenAI-provider-only behavior override this
        method (currently only :class:`~parrot.clients.openai.OpenAIClient`,
        which reuses :meth:`_chat_completion`/:meth:`_run_tool_call_loop`
        from this base while keeping its own richer ``ask()``).

        Args:
            prompt: The prompt to send to the model.
            model: The model to use, or ``None`` to use the configured one.
            max_tokens: Maximum tokens for the response.
            temperature: Sampling temperature.
            files: Files to upload before the call.
            system_prompt: System prompt to prepend.
            structured_output: Structured output definition (Pydantic model,
                dataclass, or explicit ``StructuredOutputConfig``).
            user_id: User ID for conversation memory.
            session_id: Session ID for conversation memory.
            tools: Tools to register for this call.
            use_tools: Whether to use tools; defaults to ``self.enable_tools``.
            lazy_loading: If ``True``, enable dynamic tool searching.
            max_iterations: Per-call tool-round limit, or ``None`` to use the
                client default.

        Returns:
            The response from the model.

        Raises:
            ValueError: If the resolved tool-round limit is invalid.
            NotImplementedError: If the resolved model requires Responses-API
                routing (:meth:`_is_responses_model`) and this class does not
                override ``ask()`` to handle it.
        """
        _resolved_max_iterations = self._resolve_max_iterations(max_iterations)
        turn_id = str(uuid.uuid4())
        original_prompt = prompt
        _use_tools = use_tools if use_tools is not None else self.enable_tools

        model_str = self._resolve_model(model)

        if self._is_responses_model(model_str):
            raise NotImplementedError(
                f"{type(self).__name__} does not implement Responses-API routing "
                "for this model; override ask() to handle it."
            )

        messages = self._build_messages(prompt, files, history)
        _lc_tc = self._emit_before_call(
            client_name=self.client_name,
            model=model_str,
            temperature=temperature if temperature is not None else self.temperature,
            system_prompt=system_prompt,
            has_tools=bool(_use_tools),
            parent_trace=None,
        )
        _lc_t0 = time.perf_counter()

        if files:
            for file in files:
                if isinstance(file, str):
                    file = Path(file)
                if isinstance(file, Path):
                    await self._upload_file(file)

        if lazy_loading and system_prompt:
            system_prompt += (
                "\n\nYou have access to a library of tools. Use the 'search_tools' function to find relevant tools."
            )
        elif lazy_loading and not system_prompt:
            system_prompt = (
                "You have access to a library of tools. Use the 'search_tools' function to find relevant tools."
            )

        if system_prompt:
            if isinstance(system_prompt, list):
                system_prompt = "\n\n".join(s.text for s in system_prompt)
            messages.insert(0, {"role": "system", "content": system_prompt})

        # FEAT-524: do NOT append the current turn here. _build_messages()
        # already placed it last, after the rendered history; appending again
        # sent the prompt twice and produced two consecutive `user` messages,
        # which strict-alternation providers reject.

        output_config = self._get_structured_config(structured_output)


        active_tool_names = set()
        prepared_tools = None

        if _use_tools:
            if lazy_loading:
                prepared_tools = self._prepare_lazy_tools()
                if prepared_tools:
                    active_tool_names.add("search_tools")
            else:
                prepared_tools = self._prepare_tools()

        args: dict[str, Any] = {}
        if prepared_tools:
            args["tools"] = prepared_tools
            args["tool_choice"] = "auto"

        _resolved_max_tokens = self._resolve_max_tokens(max_tokens)
        if _resolved_max_tokens is not None:
            args["max_tokens"] = _resolved_max_tokens
        if temperature:
            args["temperature"] = temperature

        if output_config:
            args["response_format"] = self._build_response_format_from(output_config)

        _used_fallback = False
        _original_model = model_str
        # FEAT-550: one call_id per ask() invocation; the pre-loop call is
        # round 1 (spec §2.2/§2.4 — every physical attempt reserves anew).
        _budget_call_id = str(uuid.uuid4())
        _budget_forced = False
        _BUDGET_CALL_CTX.set({"call_id": _budget_call_id, "round_number": 1, "phase": "work"})

        _round_t0 = time.perf_counter()
        try:
            response = await self._chat_completion(model=model_str, messages=messages, use_tools=_use_tools, **args)
        except BudgetExhausted:
            # Ordinary work denied before the tool loop even starts: the
            # owner attempts ONE tools-disabled final attempt (spec §2.3).
            response = await self._finalize_budgeted_chat(
                messages,
                model_str=model_str,
                args=args,
                all_tool_calls=[],
                pending_tool_calls=[],
                partial_text="",
                stream=False,
            )
            _budget_forced = True
            _BUDGET_CALL_CTX.set({**(_BUDGET_CALL_CTX.get() or {}), "forced": True})
        except Exception as e:
            if self._should_use_fallback(model_str, e):
                self.logger.warning(
                    "Model %s capacity error: %s. Retrying once with fallback: %s",
                    model_str,
                    e,
                    self._fallback_model,
                )
                model_str = self._fallback_model
                _used_fallback = True
                try:
                    response = await self._chat_completion(
                        model=model_str, messages=messages, use_tools=_use_tools, **args
                    )
                except Exception as fallback_exc:
                    await self._emit_failed_call_safe(
                        _lc_tc,
                        self.client_name,
                        model_str,
                        _lc_t0,
                        fallback_exc,
                    )
                    raise
            else:
                await self._emit_failed_call_safe(
                    _lc_tc,
                    self.client_name,
                    model_str,
                    _lc_t0,
                    e,
                )
                raise
        _round_duration_ms = (time.perf_counter() - _round_t0) * 1000
        result = response.choices[0].message

        def _on_round(round_number, usage, raw_usage, tool_names, duration_ms):
            self._emit_round_event(
                _lc_tc,
                client_name=self.client_name,
                model=model_str,
                round_number=round_number,
                usage=usage,
                raw_usage=raw_usage,
                tool_calls=tool_names,
                duration_ms=duration_ms,
            )

        if _budget_forced:
            # The pre-loop call above was already the ONE tools-disabled
            # final attempt (spec §2.3) — never re-enter the ordinary tool
            # loop: `args` still carries the original `tools`/`tool_choice`,
            # so looping here could re-enable tools and execute one after
            # the terminal attempt (code-reviewer finding, FEAT-550
            # wrap-up). Mirrors `_run_tool_call_loop`'s own no-tool-calls
            # trivial return shape exactly.
            all_tool_calls: list[ToolCall] = []
            round_number = 1
            accumulated_usage, _ = self._extract_completion_usage(response)
            _bq_scope_pre = current_budget_scope()
            if _bq_scope_pre is not None and getattr(result, "tool_calls", None):
                await _bq_scope_pre.ledger.set_answer_complete(False)
        else:
            result, response, all_tool_calls, accumulated_usage, round_number = await self._run_tool_call_loop(
                result=result,
                response=response,
                messages=messages,
                model_str=model_str,
                use_tools=_use_tools,
                args=args,
                session_id=current_session_id.get(),
                lazy_loading=lazy_loading,
                active_tool_names=active_tool_names,
                track_usage=True,
                initial_duration_ms=_round_duration_ms,
                on_round=_on_round,
                max_iterations=_resolved_max_iterations,
            )
        # Either the pre-loop call or a round inside the loop may have forced
        # finalization (spec §2.3) — the loop signals it via _BUDGET_CALL_CTX
        # rather than the shared 5-tuple return (other callers depend on it).
        _budget_forced = _budget_forced or bool((_BUDGET_CALL_CTX.get() or {}).get("forced"))

        messages.append({"role": "assistant", "content": result.content})

        response_text = result.content if isinstance(result.content, str) else self._json.dumps(result.content)
        final_output = None
        _bq_ask_scope = current_budget_scope()
        if output_config and not _budget_forced:
            try:
                # Known-truncated output must not reach a custom parser either.
                self._raise_if_truncated(self._extract_finish_reason(response), model=model_str)
                if output_config.custom_parser:
                    final_output = output_config.custom_parser(response_text)
                else:
                    final_output = await self._parse_structured_output(
                        response_text,
                        output_config,
                        finish_reason=self._extract_finish_reason(response),
                        model=model_str,
                    )
            except InvokeError:
                raise
            except Exception:  # noqa: BLE001 pylint: disable=broad-except
                final_output = response_text
        elif _budget_forced and output_config:
            # FEAT-550 §2.3: a budget-forced final never reaches a custom
            # parser as if it were validated — raw text, marked incomplete.
            final_output = response_text
            if _bq_ask_scope is not None:
                await _bq_ask_scope.ledger.set_answer_complete(False)

        # FEAT-524: no memory write — AbstractBot.save_conversation_turn is the single writer.

        structured_payload = None
        if final_output is not None and not (isinstance(final_output, str) and final_output == response_text):
            structured_payload = final_output

        ai_message = AIMessageFactory.from_openai(
            response=response,
            input_text=original_prompt,
            model=model_str,
            user_id=current_user_id.get(),
            session_id=current_session_id.get(),
            turn_id=turn_id,
            structured_output=structured_payload,
        )

        if accumulated_usage is not None:
            if round_number > 1:
                accumulated_usage.extra_usage["rounds"] = round_number
            ai_message.usage = accumulated_usage

        ai_message.tool_calls = all_tool_calls
        if _resolved_max_iterations is not None and round_number == _resolved_max_iterations + 2 and not _budget_forced:
            ai_message.metadata["max_iterations_reached"] = True
        if _used_fallback:
            ai_message.metadata["used_fallback_model"] = True
            ai_message.metadata["original_model"] = _original_model
            ai_message.metadata["fallback_model"] = self._fallback_model

        # FEAT-550 §2.3: every budgeted answer carries the ledger's report;
        # forced termination surfaces stop_reason="budget_exhausted" while the
        # provider's own value stays available via finish_reason below.
        if _bq_ask_scope is not None:
            if _budget_forced:
                ai_message.stop_reason = "budget_exhausted"
            ai_message.metadata["token_budget"] = (await _bq_ask_scope.ledger.report()).model_dump()

        _lc_usage = getattr(ai_message, "usage", None)
        _lc_duration_ms = (time.perf_counter() - _lc_t0) * 1000
        if ai_message.response_time is None:
            ai_message.response_time = _lc_duration_ms / 1000
        await self._emit_after_call(
            _lc_tc,
            client_name=self.client_name,
            model=model_str,
            duration_ms=_lc_duration_ms,
            input_tokens=getattr(_lc_usage, "prompt_tokens", None) if _lc_usage else None,
            output_tokens=getattr(_lc_usage, "completion_tokens", None) if _lc_usage else None,
            finish_reason=getattr(ai_message, "stop_reason", None),
            usage=_lc_usage,
        )
        return ai_message

    @request_scoped_tools
    async def resume(self, session_id: str, user_input: str, state: dict[str, Any], tools: list | None = None) -> AIMessage:
        """Resume a suspended model execution using the client tool-round limit.

        ``tools`` re-supplies the per-call tools of the suspended ``ask()``; they are not kept across the pause.


        Args:
            session_id: The session ID.
            user_input: The user's input to inject as a tool result.
            state: The suspended state containing messages and tool_call_id.

        Returns:
            The response from the model.

        Raises:
            ValueError: If the client tool-round limit is invalid.
        """
        _resolved_max_iterations = self._resolve_max_iterations(None)
        await self._ensure_client()

        # FEAT-550 §2.6: deep-copy (never mutate the caller's stored suspended
        # state). Reattachment of a suspended budget scope from the
        # TOKEN_BUDGET_STATE_KEY envelope already happened in the client-level
        # entry adapter (AbstractClient.__init_subclass__ wraps resume() and
        # calls registry.resume(state, ...) before this body runs — see
        # budget_scope.py::_enter_scope) — current_budget_scope() below
        # already reflects it; no manual reattachment needed here.
        messages = copy.deepcopy(state["messages"])
        tool_call_id = state["tool_call_id"]
        model_str = state.get("agent_name", self.model or self.default_model)
        _scope = current_budget_scope()

        messages.append({"role": "tool", "tool_call_id": tool_call_id, "name": "handoff_tool", "content": user_input})

        turn_id = str(uuid.uuid4())

        # Set before the first completion on purpose: the resumed call's first wire request is round 1 of a
        # budgeted call, the same frame ask() sets before its first request.
        _BUDGET_CALL_CTX.set({"call_id": str(uuid.uuid4()), "round_number": 1, "phase": "work"})

        response = await self._chat_completion(model=model_str, messages=messages, use_tools=True)
        result = response.choices[0].message

        _track_usage = _scope is not None
        result, response, all_tool_calls, accumulated_usage, _round_number = await self._run_tool_call_loop(
            result=result,
            response=response,
            messages=messages,
            model_str=model_str,
            use_tools=True,
            args={},
            session_id=session_id,
            record_malformed_tool_calls=False,
            default_tool_name="unknown",
            track_usage=_track_usage,
            max_iterations=_resolved_max_iterations,
        )
        _budget_forced = bool((_BUDGET_CALL_CTX.get() or {}).get("forced"))

        ai_message = AIMessageFactory.from_openai(
            response=response,
            input_text="[Resumed Conversation]",
            model=model_str,
            user_id="unknown",
            session_id=session_id,
            turn_id=turn_id,
        )
        ai_message.tool_calls = all_tool_calls
        if (
            _resolved_max_iterations is not None
            and _round_number == _resolved_max_iterations + 2
            and not _budget_forced
        ):
            ai_message.metadata["max_iterations_reached"] = True

        # FEAT-550: Attach accumulated usage and budget report
        if accumulated_usage is not None and _scope is not None:
            ai_message.usage = accumulated_usage
        if _scope is not None:
            if _budget_forced:
                ai_message.stop_reason = "budget_exhausted"
            ai_message.metadata["token_budget"] = (await _scope.ledger.report()).model_dump()

        return ai_message

    async def batch_ask(self, requests: list[dict[str, Any]]) -> list[AIMessage]:
        """Process multiple ``ask()`` requests sequentially.

        No native batch API exists for the OpenAI wire protocol; requests
        are processed one at a time via :meth:`ask`.

        Args:
            requests: A list of kwargs dicts, each forwarded to :meth:`ask`.

        Returns:
            The list of :class:`AIMessage` responses, in request order.
        """
        results = []
        for request in requests:
            result = await self.ask(**request)
            results.append(result)
        return results

    async def _upload_file(self, file_path: Path | str, purpose: str = "fine-tune") -> None:
        """Upload a file via the SDK client's ``files.create`` endpoint.

        Args:
            file_path: Path to the local file to upload.
            purpose: The SDK-defined upload purpose.
        """
        with open(file_path, "rb") as file:  # noqa: ASYNC230 — moved verbatim from gpt.py
            await self.client.files.create(file=file, purpose=purpose)

    def _encode_image_for_openai(self, image: Path | bytes | Image.Image, low_quality: bool = False) -> dict[str, Any]:
        """Encode an image as an OpenAI-shaped ``image_url`` content block.

        Args:
            image: A file path, raw bytes, or a ``PIL.Image.Image``.
            low_quality: If ``True``, request the ``"low"`` detail level.

        Returns:
            A vision-API content block dict.

        Raises:
            ImportError: If Pillow is not installed.
            FileNotFoundError: If *image* is a path that does not exist.
            ValueError: If *image* is not a recognized type.
        """
        try:
            from PIL import Image
        except ImportError as exc:
            raise ImportError("Image methods require Pillow. Install with: pip install Pillow") from exc
        if isinstance(image, Path):
            if not image.exists():
                raise FileNotFoundError(f"Image file not found: {image}")
            mime_type, _ = mimetypes.guess_type(str(image))
            mime_type = mime_type or "image/jpeg"
            with open(image, "rb") as f:
                encoded_data = base64.b64encode(f.read()).decode("utf-8")

        elif isinstance(image, bytes):
            mime_type = "image/jpeg"
            encoded_data = base64.b64encode(image).decode("utf-8")

        elif isinstance(image, Image.Image):
            buffer = io.BytesIO()
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGB")
            image.save(buffer, format="JPEG")
            encoded_data = base64.b64encode(buffer.getvalue()).decode("utf-8")
            mime_type = "image/jpeg"

        else:
            raise ValueError("Image must be a Path, bytes, or PIL.Image object.")  # noqa: TRY004

        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime_type};base64,{encoded_data}", "detail": "low" if low_quality else "auto"},
        }

    @request_scoped_tools
    async def ask_stream(
        self,
        prompt: str,
        model: Any | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        files: list[str | Path] | None = None,
        system_prompt: str | None = None,
        history: Sequence[HistoryMessage] | None = None,
        tools: list[dict[str, Any]] | None = None,
        use_tools: bool = True,
        structured_output: type | StructuredOutputConfig | None = None,
        lazy_loading: bool = False,
        **kwargs,
    ) -> AsyncIterator[str | AIMessage]:
        """Stream a response with tool-use support and conversation memory.

        Generic chat-completions streaming implementation shared by every
        ``OpenAIBaseClient`` subclass. Subclasses needing Responses-API
        routing or other OpenAI-provider-only streaming behavior override
        this method (currently only :class:`~parrot.clients.openai.OpenAIClient`).
        Routes through :meth:`_chat_completion` with ``stream=True``
        (FEAT-438 G3 — the single completion funnel) instead of calling the
        SDK directly, so a subclass's funnel override applies to streaming
        too.

        When the model requests tool calls during streaming, the tool-call
        chunks are accumulated, the tools executed between rounds, and a new
        streaming request is issued with the tool results — mirroring the
        ``_run_tool_call_loop()`` used by :meth:`ask`.

        Yields successive string chunks followed by a final
        :class:`~parrot.models.responses.AIMessage`.

        Args:
            use_tools: Whether to include tool definitions and run the
                streaming tool-call loop.  Defaults to ``True``.

        Raises:
            NotImplementedError: If the resolved model requires Responses-API
                routing and this class does not override ``ask_stream()``.
        """
        turn_id = str(uuid.uuid4())
        model_str = self._resolve_model(model)

        if self._is_responses_model(model_str):
            raise NotImplementedError(
                f"{type(self).__name__} does not implement Responses-API "
                "streaming for this model; override ask_stream() to handle it."
            )

        messages = self._build_messages(prompt, files, history)
        _lc_tc = self._emit_before_call(
            client_name=self.client_name,
            model=model_str,
            temperature=temperature if temperature is not None else self.temperature,
            system_prompt=system_prompt,
            has_tools=bool(self.tools or self._current_request_tools()) and use_tools,
            parent_trace=None,
        )
        _lc_t0 = time.perf_counter()

        if files:
            for file in files:
                if isinstance(file, str):
                    file = Path(file)
                if isinstance(file, Path):
                    await self._upload_file(file)

        if lazy_loading and system_prompt:
            system_prompt += (
                "\n\nYou have access to a library of tools. Use the 'search_tools' function to find relevant tools."
            )
        elif lazy_loading and not system_prompt:
            system_prompt = (
                "You have access to a library of tools. Use the 'search_tools' function to find relevant tools."
            )

        if system_prompt:
            if isinstance(system_prompt, list):
                system_prompt = "\n\n".join(s.text for s in system_prompt)
            messages.insert(0, {"role": "system", "content": system_prompt})


        tools_payload = None
        if use_tools and (self.tools or self._current_request_tools()):
            if lazy_loading:
                tools_payload = self._prepare_lazy_tools()
            else:
                tools_payload = self._prepare_tools()

        args: dict[str, Any] = {"stream_options": {"include_usage": True}}
        if tools_payload:
            args["tools"] = tools_payload
            args["tool_choice"] = "auto"

        max_tokens_value = self._resolve_max_tokens(max_tokens)
        if max_tokens_value is not None:
            args["max_tokens"] = max_tokens_value

        temperature_value = temperature if temperature is not None else self.temperature
        if temperature_value is not None:
            args["temperature"] = temperature_value

        output_config = self._get_structured_config(structured_output)
        if output_config:
            response_format = self._build_response_format_from(output_config)
            if response_format:
                args["response_format"] = response_format

        # ── Streaming tool-call loop ──────────────────────────────────
        # Mirrors _run_tool_call_loop() used by ask(). Each round streams
        # text and accumulates tool-call chunks; when the model finishes
        # with tool calls, they are executed between rounds and the
        # conversation continues.
        all_tool_calls: list[ToolCall] = []
        assistant_content = ""
        usage_data = None
        _max_tool_rounds = 25  # safety cap
        # FEAT-550: one call_id per ask_stream() invocation; each round is a
        # fresh physical attempt admitted before dispatch (spec §2.2/§2.4).
        _budget_call_id_s = str(uuid.uuid4())
        _budget_forced = False

        for _round in range(_max_tool_rounds):
            # Accumulate tool-call chunks by index. OpenAI streams them
            # incrementally: first chunk carries id+name, subsequent ones
            # carry argument fragments.
            _tc_accum: dict[int, dict[str, str]] = {}
            _round_content = ""
            _finish_reason: str | None = None

            _BUDGET_CALL_CTX.set({"call_id": _budget_call_id_s, "round_number": _round + 1, "phase": "work"})
            try:
                # `.parse()` cannot reliably stream every SDK's tool-calling/plain
                # responses; only prefer it when structured output was requested —
                # mirrors the pre-FEAT-438 dispatch this funnel now formalizes.
                response_stream = await self._chat_completion(
                    model=model_str, messages=messages, use_tools=not bool(output_config), stream=True, **args
                )
            except asyncio.CancelledError:
                # spec §2.3 table row 4: cancellation never starts finalization.
                raise
            except BudgetExhausted:
                # Ordinary work denied: the owner attempts ONE tools-disabled
                # final attempt, streaming its text in-band (spec §2.3/§2.4).
                partial_text = assistant_content
                final_stream = await self._finalize_budgeted_chat(
                    messages,
                    model_str=model_str,
                    args=args,
                    all_tool_calls=all_tool_calls,
                    pending_tool_calls=[],
                    partial_text=partial_text,
                    stream=True,
                )
                async for chunk in final_stream:
                    if chunk.choices:
                        choice = chunk.choices[0]
                        delta = choice.delta
                        if delta and delta.content:
                            text_chunk = delta.content
                            _round_content += text_chunk
                            assistant_content += text_chunk
                            yield text_chunk
                        _finish_reason = getattr(choice, "finish_reason", None) or _finish_reason
                    if hasattr(chunk, "usage") and chunk.usage is not None:
                        usage_data = chunk.usage
                _budget_forced = True
                if _round_content:
                    messages.append({"role": "assistant", "content": _round_content})
                _bq_scope_s = current_budget_scope()
                if _bq_scope_s is not None and _finish_reason in ("tool_calls", "length"):
                    await _bq_scope_s.ledger.set_answer_complete(False)
                break
            except Exception as _stream_exc:
                await self._emit_failed_call_safe(
                    _lc_tc,
                    self.client_name,
                    model_str,
                    _lc_t0,
                    _stream_exc,
                )
                raise

            async for chunk in response_stream:
                if chunk.choices:
                    choice = chunk.choices[0]
                    delta = choice.delta
                    if delta and delta.content:
                        text_chunk = delta.content
                        _round_content += text_chunk
                        assistant_content += text_chunk
                        yield text_chunk
                    # Accumulate streamed tool-call fragments.
                    if delta and getattr(delta, "tool_calls", None):
                        for tc_delta in delta.tool_calls:
                            idx = tc_delta.index
                            if idx not in _tc_accum:
                                _tc_accum[idx] = {
                                    "id": getattr(tc_delta, "id", None) or "",
                                    "name": "",
                                    "arguments": "",
                                }
                            if tc_delta.function:
                                if tc_delta.function.name:
                                    _tc_accum[idx]["name"] = tc_delta.function.name
                                if tc_delta.function.arguments:
                                    _tc_accum[idx]["arguments"] += tc_delta.function.arguments
                    _finish_reason = getattr(choice, "finish_reason", None) or _finish_reason
                if hasattr(chunk, "usage") and chunk.usage is not None:
                    usage_data = chunk.usage

            # ── Tool-use round: execute and loop ──────────────────────
            if _tc_accum and _finish_reason in ("tool_calls", "stop"):
                # Build assistant message with tool_calls for conversation.
                tc_serialized = []
                for idx in sorted(_tc_accum):
                    tc_info = _tc_accum[idx]
                    tc_serialized.append(
                        {
                            "id": tc_info["id"],
                            "type": "function",
                            "function": {
                                "name": tc_info["name"],
                                "arguments": tc_info["arguments"],
                            },
                        }
                    )
                messages.append(
                    {
                        "role": "assistant",
                        "content": _round_content or None,
                        "tool_calls": tc_serialized,
                    }
                )

                for idx in sorted(_tc_accum):
                    tc_info = _tc_accum[idx]
                    try:
                        tool_args = json.loads(tc_info["arguments"]) if tc_info["arguments"] else {}
                    except (json.JSONDecodeError, TypeError):
                        tool_args = {}
                    tc = ToolCall(
                        id=tc_info["id"],
                        name=tc_info["name"],
                        arguments=tool_args,
                    )
                    try:
                        start_time = time.time()
                        tool_result = await self._execute_tool(tc_info["name"], tool_args)
                        tc.result = tool_result
                        tc.execution_time = time.time() - start_time
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_info["id"],
                                "name": tc_info["name"],
                                "content": str(tool_result),
                            }
                        )
                    except Exception as e:
                        from parrot.core.exceptions import HumanInteractionInterrupt
                        from parrot.human.journal import HitlAuditUnavailable

                        if isinstance(e, HitlAuditUnavailable):
                            raise

                        if isinstance(e, HumanInteractionInterrupt):
                            e.session_id = current_session_id.get()
                            e.messages = messages
                            e.tool_call_id = tc_info["id"]
                            e.agent_name = model_str
                            _scope = current_budget_scope()
                            if _scope is not None:
                                e.state = {
                                    **(getattr(e, "state", None) or {}),
                                    TOKEN_BUDGET_STATE_KEY: await _scope.registry.suspend(_scope),
                                }
                            raise
                        elif isinstance(e, BudgetError):
                            # FEAT-550 §3 M3: budget control from a tool's own
                            # inner budgeted call must propagate to the owner —
                            # never converted into a tool result (code-reviewer
                            # finding, FEAT-550 wrap-up).
                            raise
                        tc.error = str(e)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_info["id"],
                                "name": tc_info["name"],
                                "content": str(e),
                            }
                        )
                    all_tool_calls.append(tc)
                # Continue to next streaming round.
            else:
                # No tool calls — append assistant content and break.
                if _round_content:
                    messages.append({"role": "assistant", "content": _round_content})
                break

        if usage_data is not None:
            usage = CompletionUsage.from_openai(usage_data)
        else:
            usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)

        ai_message = AIMessage(
            input=prompt,
            output=assistant_content,
            response=assistant_content,
            model=model_str,
            provider=self.client_type,
            usage=usage,
            user_id=current_user_id.get(),
            session_id=current_session_id.get(),
            turn_id=turn_id,
            tool_calls=all_tool_calls,
        )

        # FEAT-550 §2.3/§2.4: attach the ledger report to the single terminal
        # AIMessage; forced termination sets stop_reason.
        _bq_stream_scope = current_budget_scope()
        if _bq_stream_scope is not None:
            if _budget_forced:
                ai_message.stop_reason = "budget_exhausted"
            ai_message.metadata["token_budget"] = (await _bq_stream_scope.ledger.report()).model_dump()

        await self._emit_after_call(
            _lc_tc,
            client_name=self.client_name,
            model=model_str,
            duration_ms=(time.perf_counter() - _lc_t0) * 1000,
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
            finish_reason=_finish_reason,
            usage=usage,
        )
        yield ai_message

        # FEAT-524: no memory write — AbstractBot.save_conversation_turn is
        # the single writer; the `if assistant_content:` guard went with it.

    @request_scoped_tools
    async def invoke(
        self,
        prompt: str,
        *,
        output_type: type | None = None,
        structured_output: StructuredOutputConfig | None = None,
        model: str | None = None,
        system_prompt: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        use_tools: bool = False,
        tools: list | None = None,
    ) -> InvokeResult:
        """Lightweight stateless invocation routed through the completion funnel.

        Generic implementation shared by every ``OpenAIBaseClient``
        subclass. A single call is made through :meth:`_chat_completion`
        (FEAT-438 G3 — previously this bypassed the funnel entirely and
        called the SDK directly) — no conversation history, no prompt
        builder; ``use_tools=True`` is passed to the funnel so it always
        uses ``.create()`` (matching the pre-FEAT-438 behavior of never
        using ``.parse()`` here).

        Args:
            prompt: User prompt.
            output_type: Pydantic model or dataclass to parse the response into.
            structured_output: Full ``StructuredOutputConfig``; takes
                precedence over ``output_type``.
            model: Model override. Falls back to an explicitly selected
                ``self.model``, then ``_lightweight_model``, then
                ``_default_model``.
            system_prompt: System prompt override.
            max_tokens: Maximum completion tokens.
            temperature: Sampling temperature.
            use_tools: Whether to inject registered tools.
            tools: Additional tool definitions (unused — kept for interface
                parity with :class:`~parrot.clients.openai.OpenAIClient`).

        Returns:
            :class:`InvokeResult` with parsed output.

        Raises:
            InvokeError: On provider errors, or if the client is not
                initialized.
        """
        try:
            resolved_prompt = self._resolve_invoke_system_prompt(system_prompt)
            config = self._build_invoke_structured_config(output_type, structured_output)
            resolved_model = self._resolve_invoke_model(model)
            max_tokens = self._resolve_max_tokens(max_tokens, resolved_model, for_invoke=True)

            messages = [
                {"role": "system", "content": resolved_prompt},
                {"role": "user", "content": prompt},
            ]

            kwargs: dict[str, Any] = {
                "max_tokens": max_tokens,
                "temperature": temperature,
            }

            if config:
                response_format = self._build_response_format_from(config)
                if response_format:
                    kwargs["response_format"] = response_format

            if use_tools:
                tool_defs = self._prepare_tools()
                if tool_defs:
                    kwargs["tools"] = tool_defs

            if not self.client:
                raise RuntimeError(f"{type(self).__name__} not initialised. Use async context manager.")

            _budget_forced = False
            # FEAT-550: a stable call_id across the sole dispatch and any
            # follow-on finalization attempt — without this, `reserve()`'s
            # phase="final" owner check mints a fresh random call_id on each
            # `_BUDGET_CALL_CTX.get()` (empty default) and unconditionally
            # rejects the finalize dispatch as a foreign owner.
            _budget_call_id = str(uuid.uuid4())
            _BUDGET_CALL_CTX.set({"call_id": _budget_call_id, "round_number": 1, "phase": "work"})
            _lc_tc = self._emit_before_call(
                client_name=self.client_name,
                model=resolved_model,
                temperature=temperature,
                system_prompt=resolved_prompt,
                has_tools="tools" in kwargs,
                parent_trace=None,
            )
            _lc_t0 = time.perf_counter()
            _lc_terminal = False
            try:
                try:
                    response = await self._chat_completion(
                        model=resolved_model, messages=messages, use_tools=True, **kwargs
                    )
                except BudgetExhausted:
                    # invoke() is a single-shot call: the frame is the payload
                    # without tools; owner finalization still applies (spec §2.3).
                    try:
                        response = await self._finalize_budgeted_chat(
                            messages,
                            model_str=resolved_model,
                            args=kwargs,
                            all_tool_calls=[],
                            pending_tool_calls=[],
                            partial_text="",
                            stream=False,
                        )
                        _budget_forced = True
                    except BudgetExhausted as bx2:
                        _scope = current_budget_scope()
                        partial = (bx2.report or {}).pop("partial_text", "") or ""
                        invoke_result = InvokeResult(
                            output=partial,
                            output_type=None,
                            model=resolved_model,
                            usage=CompletionUsage(),
                            raw_response=None,
                        )
                        if _scope is not None:
                            invoke_result.budget_report = (await _scope.ledger.report()).model_dump()
                        _lc_terminal = True
                        await self._emit_after_call(
                            _lc_tc,
                            client_name=self.client_name,
                            model=resolved_model,
                            duration_ms=(time.perf_counter() - _lc_t0) * 1000,
                            input_tokens=None,
                            output_tokens=None,
                            finish_reason="budget_exhausted",
                        )
                        return invoke_result
            except Exception as exc:  # noqa: BLE001 — re-raised untouched below
                if not _lc_terminal:
                    _lc_terminal = True
                    await self._emit_failed_call_safe(_lc_tc, self.client_name, resolved_model, _lc_t0, exc)
                raise

            _lc_usage = CompletionUsage.from_openai(response.usage)
            _lc_terminal = True
            await self._emit_after_call(
                _lc_tc,
                client_name=self.client_name,
                model=resolved_model,
                duration_ms=(time.perf_counter() - _lc_t0) * 1000,
                input_tokens=_lc_usage.prompt_tokens,
                output_tokens=_lc_usage.completion_tokens,
                finish_reason="budget_exhausted" if _budget_forced else self._extract_finish_reason(response),
                usage=_lc_usage,
            )

            raw_text = response.choices[0].message.content or ""

            output: Any = raw_text
            if config and not _budget_forced:
                # Known-truncated output must not reach a custom parser either.
                self._raise_if_truncated(self._extract_finish_reason(response), model=resolved_model)
                if config.custom_parser:
                    output = config.custom_parser(raw_text)
                else:
                    output = await self._parse_structured_output(
                        raw_text,
                        config,
                        finish_reason=self._extract_finish_reason(response),
                        model=resolved_model,
                    )
            elif _budget_forced:
                _scope = current_budget_scope()
                if _scope is not None:
                    await _scope.ledger.set_answer_complete(False)

            usage = _lc_usage
            invoke_result = self._build_invoke_result(
                output if not _budget_forced else raw_text,
                None if _budget_forced else output_type,
                resolved_model,
                usage,
                response,
            )
            _scope = current_budget_scope()
            if _scope is not None:
                invoke_result.budget_report = (await _scope.ledger.report()).model_dump()
            return invoke_result
        except BudgetError:
            raise
        except InvokeError:
            raise
        except Exception as exc:  # noqa: BLE001 — funnel errors are wrapped into InvokeError
            raise self._handle_invoke_error(exc) from exc
