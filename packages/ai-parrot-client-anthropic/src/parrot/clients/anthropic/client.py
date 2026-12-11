from __future__ import annotations
import asyncio
from typing import AsyncIterator, Dict, List, Literal, Optional, Sequence, Tuple, Union, Any, TYPE_CHECKING
from typing import List as TypingList
import base64
import io
import re
import time
from enum import Enum
import uuid
import logging
from pathlib import Path
import mimetypes
from pydantic import BaseModel, Field
from navconfig import config

# from datamodel.exceptions import ParserError  # pylint: disable=E0611 # noqa
from ..base import AbstractClient, BatchRequest, StreamingRetryConfig, request_scoped_tools
from ...memory.render import HistoryMessage

# FEAT-524: ids are no longer ask() parameters. Response metadata and
# HumanInteractionInterrupt read them from the per-call ContextVars that
# BaseBot binds (FEAT-228), so nothing is lost by dropping the kwargs.
from parrot.observability.context import current_session_id, current_user_id

# FEAT-176: lifecycle events
from parrot.core.events.lifecycle.events import (
    ClientStreamChunkEvent,
    PromptCacheAppliedEvent,
    PromptCacheSkippedEvent,
)

# FEAT-232: AWS / Bedrock conf constants
from ...conf import (
    AWS_ACCESS_KEY,
    AWS_SECRET_KEY,
    AWS_REGION_NAME,
    AWS_SESSION_TOKEN,
    ANTHROPIC_AWS_WORKSPACE_ID,
    ANTHROPIC_AWS_API_KEY,
    BEDROCK_AWS_REGION,
    AWS_BEARER_TOKEN_BEDROCK,
)

if TYPE_CHECKING:
    # Type-check-only imports — keep IDE/mypy support without forcing the
    # SDKs to be installed at runtime when this client is unused.
    from anthropic import AsyncAnthropic, AsyncAnthropicBedrock, AsyncAnthropicAWS
    from parrot.clients.anthropic.backends import AnthropicBackendProtocol
    from PIL import Image
from ...models import (
    AIMessage,
    AIMessageFactory,
    ToolCall,
    OutputFormat,
    StructuredOutputConfig,
    CompletionUsage,
    ObjectDetectionResult,
)
from ...models.responses import InvokeResult
from ...exceptions import InvokeError, ResponseRefusedError
from .models import ClaudeModel
from ...models.outputs import SentimentAnalysis, ProductReview
from ...utils.http_logging import quiet_http_loggers

logging.getLogger("anthropic").setLevel(logging.WARNING)
# Silence the underlying HTTP stack used by the Anthropic SDK; its DEBUG
# traces (connect_tcp/start_tls) are pure noise for callers of this client.
# Covers the httpx2/httpcore2 names too — see parrot.utils.http_logging.
quiet_http_loggers()

# FEAT-232: backend selector type alias.
AnthropicBackend = Literal["direct", "bedrock", "aws"]
BETA_PAYLOAD_KEYS: tuple = ("betas", "fallbacks")
REFUSAL_STOP_REASON: str = "refusal"


class _NormalizedObjectBox(BaseModel):
    """One detected object; box is [ymin, xmin, ymax, xmax] normalised to 0-1000."""

    label: str = Field(default="unknown")
    box_2d: List[int] = Field(..., min_length=4, max_length=4)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class _NormalizedObjectBoxes(BaseModel):
    """Structured-output envelope for ``AnthropicClient.detect_objects``."""

    objects: List[_NormalizedObjectBox] = Field(default_factory=list)


class AnthropicClient(AbstractClient):
    """Client for interacting with the Anthropic API using the official SDK."""

    # Per-call ``tools=`` are bound by @request_scoped_tools, never registered.
    supports_enforced_request_tools: bool = True

    # anthropic SDK 2.x sends API version 2026-10-21; keep raw-HTTP calls
    # (batch results download) on the same version.
    version: str = "2026-10-21"
    client_type: str = "anthropic"
    client_name: str = "claude"
    # env vars holding the server-side API key (read by ``has_server_credentials``; never returned to callers)
    credential_env = ("ANTHROPIC_API_KEY",)

    # FEAT-523 folder-convention attributes (read by LLMFactory). Includes
    # the PROVIDER_BACKEND keys (bedrock/anthropic-aws) so future entry-point
    # discovery / list_providers() see them too (spec §7 gotcha).
    provider_keys: tuple[str, ...] = ("claude", "anthropic", "bedrock", "anthropic-aws")
    models: type[Enum] = ClaudeModel
    use_session: bool = False
    _default_model: str = ClaudeModel.SONNET_5_5.value
    _fallback_model: str = ClaudeModel.SONNET_5_5.value
    _lightweight_model: str = "claude-haiku-4-5-20251001"
    # FEAT-181: Anthropic caches system prefixes ≥ 1024 tokens.
    _min_cache_tokens: int = 1024

    # The Anthropic SDK requires a non-None int (_calculate_nonstreaming_timeout
    # multiplies by it), so this MUST stay non-None.
    #
    # 21,333 — not a round number, and not a model limit. ``ask()`` and
    # ``invoke()`` both go through the SDK's NON-streaming
    # ``messages.create()``, and the SDK refuses such a request outright when
    # ``3600 * max_tokens / 128_000 > 600`` ("Streaming is required for
    # operations that may take longer than 10 minutes",
    # ``_base_client.py::_calculate_nonstreaming_timeout``). That inequality
    # solves to ``max_tokens <= 21_333``, so anything larger raises a
    # ``ValueError`` locally before a request is ever sent — a raised default
    # would break every call rather than lengthen it.
    #
    # This ceiling is the transport's, not the model's: the same Claude models
    # accept 65,536 through :class:`~parrot.clients.amazon.bedrock.BedrockConverseClient`
    # (boto3 Converse, verified live 2026-09-03), which is why that client sets
    # its own, much larger values. Lifting this one means teaching ``invoke()``
    # to stream for large budgets — a separate change.
    _default_max_tokens: int = 21333
    REFUSAL_FALLBACK_BETA: str = "server-side-fallback-2026-07-01"
    _refusal_fallbacks: Union[str, List[str], None] = None
    REFUSAL_FALLBACK_MODEL_PREFIXES: tuple = (
        "claude-fable-5",
        "claude-mythos-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    )

    def __init__(
        self,
        api_key: str = None,
        base_url: str = "https://api.anthropic.com",
        backend: AnthropicBackend = "direct",
        aws_access_key: Optional[str] = None,
        aws_secret_key: Optional[str] = None,
        aws_session_token: Optional[str] = None,
        aws_region: Optional[str] = None,
        workspace_id: Optional[str] = None,
        aws_profile: Optional[str] = None,
        region_prefix: Optional[str] = None,
        *,
        refusal_fallbacks: Union[None, Literal["default"], Sequence[Union[str, ClaudeModel]]] = None,
        **kwargs,
    ):
        """Initialise an Anthropic client.

        Args:
            api_key: Anthropic API key.  For the ``direct`` backend this is
                the api.anthropic.com key, defaulting to the
                ``ANTHROPIC_API_KEY`` navconfig / env value.  For the ``aws``
                backend it is the Claude-on-AWS workspace key, defaulting to
                ``ANTHROPIC_AWS_API_KEY`` (a different credential — the direct
                key is not valid against a workspace).
            base_url: Base URL for the direct Anthropic API.
            backend: Transport backend — ``"direct"`` (default), ``"bedrock"``,
                or ``"aws"``.
            aws_access_key: AWS access key ID.  Resolved: kwarg → conf/env → None
                (SDK chain).
            aws_secret_key: AWS secret access key.  Same resolution order.
            aws_session_token: Optional STS session token.  Same resolution order.
            aws_region: AWS region (e.g. ``"us-east-1"``).  For the ``bedrock``
                backend, prefers the Bedrock-specific ``BEDROCK_AWS_REGION`` env
                var over the general ``AWS_REGION_NAME`` to avoid region
                pollution from other services.
            workspace_id: Claude-on-AWS workspace ID (``aws`` backend only;
                **mandatory** for that backend — the SDK raises at construction
                without it).  Env/conf constant: ``ANTHROPIC_AWS_WORKSPACE_ID``.
            aws_profile: Optional AWS named profile.  Passed through to the SDK
                as-is; ``None`` → omitted.
            region_prefix: Cross-region inference-profile prefix for the
                ``bedrock`` backend (e.g. ``"us"``, ``"eu"``, ``"apac"``).
                When provided, model IDs are translated to
                ``"<prefix>.anthropic.<id>-vN:0"`` form.  ``None`` → no prefix.
            refusal_fallbacks: Opt-in direct-provider fallback mode. ``"default"``
                delegates fallback selection to Anthropic; a sequence specifies
                fallback model IDs. Unsupported backends ignore this option.
            **kwargs: Forwarded to :class:`~parrot.clients.base.AbstractClient`.
        """
        self.api_key = api_key or config.get("ANTHROPIC_API_KEY")
        self.base_url = base_url
        self.backend: AnthropicBackend = backend
        self._backend_name: str = backend

        # ── FEAT-232: credential resolution — kwarg → parrot.conf/env → None ─
        # parrot.conf constants already back-fall to env vars via navconfig,
        # so we only need one fallback level here.
        _access_key = aws_access_key or AWS_ACCESS_KEY
        _secret_key = aws_secret_key or AWS_SECRET_KEY
        _session_token = aws_session_token or AWS_SESSION_TOKEN
        # FIX-4: for Bedrock, prefer the Bedrock-specific region env var so that
        # a general AWS_REGION_NAME set for other services (e.g. DynamoDB in
        # eu-west-1) does not silently override the intended Bedrock region.
        # Resolution order: explicit kwarg → BEDROCK_AWS_REGION → None (boto3 chain).
        _bedrock_region = aws_region or BEDROCK_AWS_REGION
        # For the aws-workspace backend keep using the general AWS_REGION_NAME fallback.
        _region = aws_region or AWS_REGION_NAME
        _workspace_id = workspace_id or ANTHROPIC_AWS_WORKSPACE_ID
        # A Claude-on-AWS workspace is billed and scoped through AWS and does
        # NOT accept the direct api.anthropic.com key, so the "aws" backend
        # takes its own credential. Fall back to ANTHROPIC_API_KEY only as a
        # last resort, for setups that reuse one key across both.
        _aws_api_key = api_key or ANTHROPIC_AWS_API_KEY or self.api_key

        # ── Instantiate the matching backend strategy ─────────────────────────
        from .backends import DirectBackend, BedrockBackend, AWSWorkspaceBackend

        if backend == "bedrock":
            # A Bedrock API key (AWS_BEARER_TOKEN_BEDROCK) wins over the AWS keys
            # read from conf: those are often another service's (S3), and the SDK
            # refuses a key and AWS credentials together. AWS keys passed as kwargs
            # are used instead of the key, but the SDK still reads the key from the
            # process env, so a key exported there plus explicit AWS kwargs is
            # unsupported (the SDK raises "Cannot specify both").
            _explicit_aws = bool(aws_access_key or aws_secret_key or aws_session_token)
            _bedrock_key = (None if _explicit_aws else AWS_BEARER_TOKEN_BEDROCK) or None
            self._backend: "AnthropicBackendProtocol" = BedrockBackend(
                aws_region=_bedrock_region,
                aws_access_key=None if _bedrock_key else _access_key,
                aws_secret_key=None if _bedrock_key else _secret_key,
                aws_session_token=None if _bedrock_key else _session_token,
                region_prefix=region_prefix,
                api_key=_bedrock_key,
            )
        elif backend == "aws":
            self._backend = AWSWorkspaceBackend(
                aws_region=_region,
                workspace_id=_workspace_id,
                api_key=_aws_api_key,
                aws_access_key=_access_key,
                aws_secret_key=_secret_key,
                aws_session_token=_session_token,
                aws_profile=aws_profile,
            )
        else:
            self._backend = DirectBackend(api_key=self.api_key)

        # NOTE: no self.client = None — base class owns the per-loop cache as a property.
        # FIX-3: x-api-key is only meaningful for the direct backend; Bedrock/AWS
        # backends authenticate via SigV4 / SDK chain — sending "None" as a header
        # value would be both incorrect and potentially confusing.
        self.base_headers = {
            "Content-Type": "application/json",
            "anthropic-version": self.version,
        }
        if self._backend_name == "direct" and self.api_key:
            self.base_headers["x-api-key"] = self.api_key
        super().__init__(**kwargs)

        if refusal_fallbacks is None or refusal_fallbacks == "default":
            self._refusal_fallbacks = refusal_fallbacks
        elif isinstance(refusal_fallbacks, str):
            raise ValueError(f'refusal_fallbacks must be "default" or a sequence of models, got {refusal_fallbacks!r}')
        else:
            self._refusal_fallbacks = [self._model_str(model) for model in refusal_fallbacks] or None

        if self._refusal_fallbacks is not None and self._backend_name != "direct":
            self.logger.warning(
                "AnthropicClient: refusal_fallbacks is only supported on the direct backend; ignoring it for %s.",
                self._backend_name,
            )

    # FEAT-232 observability: map the active backend to the ``client_name`` carried
    # on lifecycle events, which ``resolve_gen_ai_system`` turns into the OTel
    # ``gen_ai.provider.name`` / ``gen_ai.system`` value (see
    # observability/attributes.py::PROVIDER_TO_GEN_AI_SYSTEM). Bedrock-served
    # Claude is a distinct provider in OpenLIT (``aws.bedrock``); the direct and
    # aws-workspace backends are both the Anthropic API (``anthropic``).
    _BACKEND_TELEMETRY_NAME: dict[str, str] = {
        "direct": "anthropic",
        "bedrock": "anthropic-bedrock",
        "aws": "anthropic",
    }

    @property
    def _telemetry_client_name(self) -> str:
        """Return the ``client_name`` for telemetry events given the active backend."""
        return self._BACKEND_TELEMETRY_NAME.get(self._backend_name, "anthropic")

    async def get_client(self) -> "Union[AsyncAnthropic, AsyncAnthropicBedrock, AsyncAnthropicAWS]":
        """Build and return the appropriate SDK client for the active backend.

        Delegates to the backend strategy object's ``build_client()`` method.
        On ``backend="direct"`` this is byte-for-byte equivalent to the
        pre-FEAT-232 behaviour (``AsyncAnthropic(api_key=…, max_retries=2)``).

        Returns:
            An ``AsyncAnthropic``, ``AsyncAnthropicBedrock``, or
            ``AsyncAnthropicAWS`` instance depending on ``self.backend``.

        Raises:
            ImportError: When the required SDK extra is not installed.
            ValueError: When mandatory fields for the ``"aws"`` backend are
                missing (``aws_region`` / ``workspace_id``).
        """
        return await self._backend.build_client()

    def _resolve_model(self, model) -> str:
        """Resolve and translate a model argument for the active backend.

        Applies the same ``model.value if isinstance(model, ClaudeModel)``
        normalisation that all call sites used inline, then feeds the result
        through ``self._backend.translate_model()`` so Bedrock IDs are applied
        uniformly at every model-resolution site.

        Args:
            model: A model identifier — a :class:`~parrot.clients.anthropic.models.ClaudeModel`
                enum member, a plain string, or ``None``.  ``None`` / falsy
                values fall back to ``self.model`` then ``self.default_model``.

        Returns:
            A resolved, backend-translated model ID string.
        """
        raw = (model.value if isinstance(model, ClaudeModel) else model) or (self.model or self.default_model)
        return self._backend.translate_model(raw)

    def _is_capacity_error(self, error: Exception) -> bool:
        """Detect Anthropic capacity errors using SDK exception types."""
        from anthropic import RateLimitError, APIStatusError

        if isinstance(error, RateLimitError):
            return True
        if isinstance(error, APIStatusError) and error.status_code in (429, 503, 529):
            return True
        return super()._is_capacity_error(error)

    def _is_retryable_error(self, error: Exception) -> bool:
        """Errors the SDK's own ``max_retries`` would have retried (FEAT-968).

        Under a ``retry_policy`` the SDK is switched to ``max_retries=0``, so the policy must cover at least
        what the SDK retried: connection errors, timeouts, ``InternalServerError`` and status 408/409/5xx,
        plus the capacity errors (429/503/529). ``BudgetError`` / ``CancelledError`` are excluded by
        ``_retry_call`` itself.
        """
        from anthropic import APIConnectionError, APIStatusError, APITimeoutError, InternalServerError

        if isinstance(error, (APIConnectionError, APITimeoutError, InternalServerError)):
            return True
        if isinstance(error, APIStatusError) and (error.status_code in (408, 409) or error.status_code >= 500):
            return True
        return self._is_capacity_error(error)

    # ── Model-capability guards ─────────────────────────────────────────────
    # API version 2026-10-21 (anthropic SDK 2.x) removed the sampling
    # parameters (``temperature`` / ``top_p`` / ``top_k``): sending any returns
    # a 400 on every model, even at its default value. Some models also reject
    # an explicit ``thinking={"type":"disabled"}`` — the param must be omitted.
    SAMPLING_PARAMS: tuple = ("temperature", "top_p", "top_k")

    @staticmethod
    def _model_str(model) -> str:
        """Normalise a model identifier (str / ``ClaudeModel`` / None) to a str."""
        if isinstance(model, ClaudeModel):
            return model.value
        return model or ""

    @classmethod
    def _rejects_sampling_params(cls, model) -> bool:
        """Whether the model 400s on ``temperature`` / ``top_p`` / ``top_k``.

        Always True since API version 2026-10-21, which removed the sampling
        parameters for every model. ``model`` is kept for callers (e.g. the
        Studio catalog) that ask per model.
        """
        return True

    @classmethod
    def unsupported_params(cls, model) -> list:
        """Request params ``model`` rejects (the Studio ``/catalog/model-params`` reports exactly these)."""
        return list(cls.SAMPLING_PARAMS) if cls._rejects_sampling_params(model) else []

    _REJECTS_THINKING_DISABLED_PATTERN = re.compile(r"(?:^|\.)claude-(?:fable-|mythos-|opus-5-5|sonnet-5-5)")
    _REJECTS_THINKING_BUDGET_PATTERN = re.compile(
        r"(?:^|\.)claude-(?:fable-|mythos-|opus-5|opus-4-[78]|sonnet-5|haiku-5)"
    )

    @classmethod
    def _rejects_explicit_thinking_disabled(cls, model) -> bool:
        """Whether an explicit ``thinking={"type": "disabled"}`` returns a 400.

        Fable 5/5.1/5.2, Opus 5.5, and Sonnet 5.5 always reject it.
        Opus 5 and Haiku 5.5 reject it only at effort xhigh/max (not
        guarded here — let the API error surface for that case).
        Opus 4.7/4.8 still accept ``disabled``.
        """
        return bool(cls._REJECTS_THINKING_DISABLED_PATTERN.search(cls._model_str(model)))

    @classmethod
    def _rejects_thinking_budget(cls, model: Any) -> bool:
        """Whether the model rejects enabled thinking with a fixed token budget."""
        return bool(cls._REJECTS_THINKING_BUDGET_PATTERN.search(cls._model_str(model)))

    def _sanitize_payload_for_model(self, payload: dict) -> dict:
        """Drop params the API version / model rejects.

        - ``temperature`` / ``top_p`` / ``top_k`` are always removed: API
          version 2026-10-21 returns a 400 for them on every model, and the
          SDK 2.x ``messages.create()`` signature no longer has them. They are
          never relayed through ``extra_body`` (that would still 400). Calls
          sample with the defaults (``temperature`` 1.0).
        - Fable 5/5.1/5.2, Opus 5.5, Sonnet 5.5: drop an explicit
          ``thinking={"type": "disabled"}`` (must be omitted, not sent).
        - Budget-rejecting models rewrite enabled thinking with a fixed token
          budget to adaptive thinking, preserving ``display`` when provided.

        Applied just before every ``messages.create`` / ``messages.stream``
        call and to every Message Batch request's ``params``, so all
        payload-building paths are covered uniformly. Mutates and returns
        ``payload``.
        """
        model = payload.get("model", "")
        for param in self.SAMPLING_PARAMS:
            if payload.pop(param, None) is not None:
                self.logger.debug(
                    "AnthropicClient: dropped '%s' for %s — API version %s " "does not accept sampling params.",
                    param,
                    model,
                    self.version,
                )
        thinking = payload.get("thinking")
        if (
            isinstance(thinking, dict)
            and thinking.get("type") == "disabled"
            and self._rejects_explicit_thinking_disabled(model)
        ):
            payload.pop("thinking", None)
            self.logger.debug(
                "AnthropicClient: dropped thinking={type:disabled} — %s " "requires the 'thinking' param omitted.",
                model,
            )
        elif isinstance(thinking, dict) and thinking.get("type") == "enabled" and self._rejects_thinking_budget(model):
            adaptive_thinking = {"type": "adaptive"}
            if "display" in thinking:
                adaptive_thinking["display"] = thinking["display"]
            payload["thinking"] = adaptive_thinking
            self.logger.debug(
                "AnthropicClient: rewrote enabled thinking with a fixed budget to adaptive thinking for %s.",
                model,
            )
        return payload

    def _messages_resource(self, payload: dict, *, client: Any = None) -> Any:
        """Select a Messages resource and remove unsupported beta-only keys.

        ``client`` overrides ``self.client`` (used to pass the no-retry SDK view).
        """
        sdk = client if client is not None else self.client
        beta_keys = [key for key in BETA_PAYLOAD_KEYS if payload.get(key)]
        beta = getattr(sdk, "beta", None)
        if beta_keys and beta is not None:
            return beta.messages

        dropped_keys = [key for key in BETA_PAYLOAD_KEYS if key in payload]
        for key in dropped_keys:
            payload.pop(key)
        if dropped_keys:
            self.logger.warning(
                "AnthropicClient: dropped beta-only payload keys without a beta SDK namespace: %s",
                ", ".join(dropped_keys),
            )
        return sdk.messages

    def _apply_refusal_fallbacks(self, payload: dict) -> dict:
        """Decorate eligible direct requests in place while preserving explicit fallbacks."""
        if (
            self._refusal_fallbacks is None
            or self._backend_name != "direct"
            or "fallbacks" in payload
            or not self._model_str(payload.get("model")).startswith(self.REFUSAL_FALLBACK_MODEL_PREFIXES)
        ):
            return payload

        if self._refusal_fallbacks == "default":
            payload["fallbacks"] = "default"
        else:
            payload["fallbacks"] = [{"model": model} for model in self._refusal_fallbacks]

        betas = payload.get("betas", [])
        if self.REFUSAL_FALLBACK_BETA not in betas:
            payload["betas"] = [*betas, self.REFUSAL_FALLBACK_BETA]
        return payload

    async def _sdk_create(self, payload: dict) -> Any:
        """Sanitize and dispatch a non-streaming Messages request.

        Without ``retry_policy`` this is one plain dispatch. With a policy the request goes through the
        SDK view ``with_options(max_retries=0)`` and ``_retry_call`` so the policy alone bounds the attempts
        (FEAT-968). The resource is selected once, outside the retried call, so every attempt sends the
        same body.
        """
        if self._refusal_fallbacks is not None:
            payload = dict(payload)
        payload = self._apply_refusal_fallbacks(payload)
        payload = self._sanitize_payload_for_model(payload)
        if self.retry_policy is None:
            return await self._messages_resource(payload).create(**payload)
        view = self.client.with_options(max_retries=0)
        resource = self._messages_resource(payload, client=view)
        return await self._retry_call(lambda: resource.create(**payload), retry_on=self._is_retryable_error)

    def _sdk_stream(self, payload: dict) -> Any:
        """Sanitize and return the selected SDK streaming context manager."""
        if self._refusal_fallbacks is not None:
            payload = dict(payload)
        payload = self._apply_refusal_fallbacks(payload)
        payload = self._sanitize_payload_for_model(payload)
        return self._messages_resource(payload).stream(**payload)

    @staticmethod
    def _replayable_content(content: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Restore the wire key ``from`` on dumped fallback blocks before they are replayed."""
        return [
            (
                {("from" if key == "from_" else key): value for key, value in block.items()}
                if block.get("type") == "fallback"
                else block
            )
            for block in content
        ]

    @staticmethod
    def _fallback_details(response: Any, requested_model: Optional[str] = None) -> Optional[Dict[str, str]]:
        """Describe a server-side fallback as ``{"from": <model id>, "to": <model id>}``.

        The last ``fallback`` content block wins. A turn where the requested model never ran
        carries no block; there the only signal is a ``fallback_message`` entry in
        ``usage.iterations``, reported with ``requested_model`` as ``from``. The SDK nests each
        block hop as ``BetaFallbackInfo`` and dumps ``from`` as ``from_``; both SDK objects and
        dumped dicts are accepted.
        """

        def read(source: Any, key: str) -> Any:
            return source.get(key) if isinstance(source, dict) else getattr(source, key, None)

        content = read(response, "content")
        for block in reversed(content if isinstance(content, list) else []):
            if read(block, "type") != "fallback":
                continue
            if isinstance(block, dict):
                source = block.get("from", block.get("from_"))
            else:
                source = getattr(block, "from_", getattr(block, "from", None))
            source, target = (
                hop.get("model") if isinstance(hop, dict) else getattr(hop, "model", hop)
                for hop in (source, read(block, "to"))
            )
            if source and target:
                return {"from": str(source), "to": str(target)}
            break

        iterations = read(read(response, "usage"), "iterations")
        for entry in reversed(iterations if isinstance(iterations, list) else []):
            if requested_model and read(entry, "type") == "fallback_message" and read(entry, "model"):
                return {"from": str(requested_model), "to": str(read(entry, "model"))}
        return None

    def _annotate_response(
        self, ai_message: AIMessage, response: Any, *, requested_model: Optional[str] = None
    ) -> AIMessage:
        """Record a served fallback and a provider refusal on ``ai_message``."""
        fallback = self._fallback_details(response, requested_model)
        if fallback is not None:
            ai_message.metadata["refusal_fallback"] = fallback
            ai_message.model = fallback["to"]
        refusal = self._refusal_details(response)
        if refusal is not None:
            ai_message.metadata["refusal"] = refusal
            self.logger.warning(
                "AnthropicClient: response refused by model %s (category=%s)",
                ai_message.model,
                refusal["category"],
            )
        return ai_message

    @staticmethod
    def _refusal_details(response: Any) -> Optional[Dict[str, Optional[str]]]:
        """Return refusal details for an SDK response object or response dictionary."""
        if isinstance(response, dict):
            stop_reason = response.get("stop_reason")
            stop_details = response.get("stop_details")
        else:
            stop_reason = getattr(response, "stop_reason", None)
            stop_details = getattr(response, "stop_details", None)

        if stop_reason != REFUSAL_STOP_REASON:
            return None

        if isinstance(stop_details, dict):
            category = stop_details.get("category")
            explanation = stop_details.get("explanation")
        else:
            category = getattr(stop_details, "category", None)
            explanation = getattr(stop_details, "explanation", None)

        return {"category": category, "explanation": explanation}

    def _raise_if_refused(self, response: Any, *, model: Optional[str] = None) -> None:
        """Raise a typed error before a refused response reaches a structured parser."""
        details = self._refusal_details(response)
        if details is None:
            return

        if model is None:
            if isinstance(response, dict):
                model = response.get("model")
            else:
                model = getattr(response, "model", None)

        model_part = f" from model {model!r}" if model else ""
        raise ResponseRefusedError(
            f"Response{model_part} was refused by the provider.",
            category=details["category"],
            explanation=details["explanation"],
            model=model,
        )

    # ── FEAT-181: Prompt Caching ───────────────────────────────────────────

    def _segments_to_anthropic_blocks(self, segments: list) -> list:
        """Merge eligible runs and mark the last four cacheable system blocks.

        Anthropic requires the ``system`` field to be a list of content blocks
        when using ``cache_control``, and accepts at most four markers.
        Consecutive cacheable segments are merged into one block (texts joined
        with a blank line); each non-cacheable segment stays its own block.
        The last cacheable segment of the whole list is always kept as a
        separate block, so it gets its own cache boundary. Joining the block
        texts with a blank line yields the same text as joining the segment
        texts.

        Args:
            segments: List of
                :class:`~parrot.bots.prompts.segments.CacheableSegment` objects.

        Returns:
            List of ``{"type": "text", "text": ...}`` dicts, with
            ``"cache_control": {"type": "ephemeral"}`` on the last four
            cacheable blocks.
        """
        MAX_CACHE_BLOCKS = 4
        last_cacheable = max((i for i, seg in enumerate(segments) if seg.cacheable), default=None)
        # Each group is (cacheable, texts); one group becomes one block.
        groups: List[Tuple[bool, List[str]]] = []
        for index, seg in enumerate(segments):
            extends_run = seg.cacheable and index != last_cacheable and bool(groups) and groups[-1][0]
            # The final cacheable segment never joins the preceding run.
            if extends_run:
                groups[-1][1].append(seg.text)
            else:
                groups.append((seg.cacheable, [seg.text]))

        blocks: List[dict] = [{"type": "text", "text": "\n\n".join(texts)} for _, texts in groups]
        eligible = [block for block, (cacheable, _) in zip(blocks, groups, strict=True) if cacheable]
        for block in eligible[-MAX_CACHE_BLOCKS:]:
            block["cache_control"] = {"type": "ephemeral"}
        if len(eligible) > MAX_CACHE_BLOCKS:
            self.logger.debug(
                "AnthropicClient: max %d cache_control blocks; %d leading cacheable block(s) sent unmarked",
                MAX_CACHE_BLOCKS,
                len(eligible) - MAX_CACHE_BLOCKS,
            )
        return blocks

    def _apply_cache_hints(
        self,
        payload: dict,
        segments: list,
        trace_context=None,
    ) -> dict:
        """Apply Anthropic cache_control blocks to the payload system prompt.

        FEAT-181 — overrides AbstractClient no-op.

        Args:
            payload: The request payload dict.
            segments: List of
                :class:`~parrot.bots.prompts.segments.CacheableSegment` objects.
            trace_context: Optional W3C trace context for event correlation.
                When ``None``, a new root trace is created for the event.

        Returns:
            The payload with ``system`` replaced by a list of content blocks
            when segments are present; unchanged otherwise.
        """
        import hashlib as _hashlib
        from parrot.core.events.lifecycle import TraceContext as _TC

        tc = trace_context if trace_context is not None else _TC.new_root()
        if not segments:
            self.events.emit_nowait(
                PromptCacheSkippedEvent(
                    trace_context=tc,
                    client_name=self._telemetry_client_name,
                    model=payload.get("model", ""),
                    reason="no_segments",
                    source_type="client",
                    source_name="anthropic",
                )
            )
            return payload
        blocks = self._segments_to_anthropic_blocks(segments)
        payload["system"] = blocks
        # Emit cache-applied event (fire-and-forget)
        cacheable_segs = [s for s in segments if s.cacheable]
        seg_hashes = tuple(_hashlib.sha256(s.text.encode()).hexdigest() for s in cacheable_segs)
        est_tokens = sum(len(s.text) // 4 for s in cacheable_segs)
        self.events.emit_nowait(
            PromptCacheAppliedEvent(
                trace_context=tc,
                client_name=self._telemetry_client_name,
                model=payload.get("model", ""),
                blocks_marked=sum(1 for b in blocks if isinstance(b, dict) and "cache_control" in b),
                est_tokens=est_tokens,
                segment_hashes=seg_hashes,
                source_type="client",
                source_name="anthropic",
            )
        )
        return payload

    @request_scoped_tools
    async def ask(
        self,
        prompt: str,
        model: Union[Enum, str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        system_prompt: Optional[str] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: Optional[bool] = None,
        deep_research: bool = False,
        background: bool = False,
        lazy_loading: bool = False,
        context_1m: bool = False,
    ) -> AIMessage:
        """Ask Claude a question, optionally with rendered conversation history.

        Args:
            history: Already-rendered conversation history supplied by the
                owning bot (FEAT-524). The client formats it for the Anthropic
                API and never loads or persists history itself.
            use_tools: If None, uses instance default. If True/False, overrides for this call.
            deep_research: If True, use enhanced system prompt for thorough research
            background: If True, execute research in background mode (not yet supported)
            lazy_loading: If True, enable dynamic tool searching
        """
        await self._ensure_client()

        # If use_tools is None, use the instance default
        _use_tools = use_tools if use_tools is not None else self.enable_tools

        # For deep research, automatically enable tools
        if deep_research:
            _use_tools = True
            self.logger.info("Deep research mode enabled: activating enhanced research prompt and tools")

        model = self._resolve_model(model)
        # Generate unique turn ID for tracking
        turn_id = str(uuid.uuid4())
        original_prompt = prompt

        messages = self._build_messages(prompt, files, history)

        # FEAT-176: lifecycle event — BeforeClientCallEvent
        import time as _lc_time

        _lc_tc = self._emit_before_call(
            client_name=self._telemetry_client_name,
            model=model,
            temperature=temperature if temperature is not None else self.temperature,
            system_prompt=self._resolve_system_prompt(system_prompt),
            has_tools=bool(_use_tools),
            parent_trace=None,
        )
        _lc_t0 = _lc_time.perf_counter()

        # Enhance system prompt for deep research mode
        if deep_research:
            research_prompt = self._get_deep_research_system_prompt()
            # FEAT-181: guard against List[CacheableSegment] + string concatenation
            _sp = self._resolve_system_prompt(system_prompt) if isinstance(system_prompt, list) else system_prompt
            system_prompt = f"{_sp}\n\n{research_prompt}" if _sp else research_prompt

        # Lazy loading system prompt
        if lazy_loading:
            search_prompt = (
                "You have access to a library of tools. Use the 'search_tools' function to find relevant tools."
            )
            # FEAT-181: guard against List[CacheableSegment] + string concatenation
            _sp = self._resolve_system_prompt(system_prompt) if isinstance(system_prompt, list) else system_prompt
            system_prompt = f"{_sp}\n\n{search_prompt}" if _sp else search_prompt

        output_config = self._get_structured_config(structured_output)

        if structured_output:
            schema_instruction = output_config.format_schema_instruction()
            # FEAT-181: guard against List[CacheableSegment] + string concatenation
            _sp = self._resolve_system_prompt(system_prompt) if isinstance(system_prompt, list) else system_prompt
            system_prompt = f"{_sp}\n\n{schema_instruction}" if _sp else schema_instruction

        # Anthropic SDK requires max_tokens to be a non-None int;
        # _calculate_nonstreaming_timeout() does `int * max_tokens`.
        _max_tokens = self._resolve_max_tokens(max_tokens)
        payload = {
            "model": model,
            "max_tokens": _max_tokens,
            "temperature": temperature or self.temperature,
            "messages": messages,
        }

        if system_prompt:
            if isinstance(system_prompt, list):
                # FEAT-181: List of CacheableSegments — translate to cache blocks.
                payload = self._apply_cache_hints(payload, system_prompt)
            else:
                payload["system"] = system_prompt

        if context_1m:
            payload["betas"] = ["context-1m-2025-08-07"]

        # LAZY LOADING LOGIC
        active_tool_names = set()

        if _use_tools:
            if lazy_loading:
                prepared = self._prepare_lazy_tools()
                if prepared:
                    payload["tools"] = prepared
                    active_tool_names.add("search_tools")
            else:
                payload["tools"] = self._prepare_tools()

        # Track tool calls for the response
        all_tool_calls = []
        used_fallback = False
        served_fallback = None

        # FEAT-397: per-round token usage accumulation across the tool loop
        _lc_round_number = 0
        _lc_accumulated_usage: "Optional[CompletionUsage]" = None

        # Handle tool calls in a loop
        while True:
            # FEAT-397: time this round's SDK call for the round event's duration_ms
            _lc_round_t0 = _lc_time.perf_counter()
            # Use the Anthropic SDK to create messages
            try:
                response = await self._sdk_create(payload)
            except Exception as e:
                if self._should_use_fallback(payload["model"], e):
                    self.logger.warning(
                        "Model %s capacity error: %s. Retrying with fallback: %s",
                        payload["model"],
                        e,
                        self._fallback_model,
                    )
                    payload["model"] = self._backend.translate_model(self._fallback_model)
                    used_fallback = True
                    try:
                        response = await self._sdk_create(payload)
                    except Exception as fallback_exc:
                        await self._emit_failed_call_safe(
                            _lc_tc,
                            self._telemetry_client_name,
                            payload["model"],
                            _lc_t0,
                            fallback_exc,
                        )
                        raise
                else:
                    await self._emit_failed_call_safe(
                        _lc_tc,
                        self._telemetry_client_name,
                        payload["model"],
                        _lc_t0,
                        e,
                    )
                    raise
            # Convert Message object to dict for compatibility
            result = response.model_dump()
            result["content"] = self._replayable_content(result.get("content", []))
            round_fallback = self._fallback_details(result, payload["model"])
            served_fallback = round_fallback or served_fallback
            _lc_round_number += 1
            _lc_round_duration_ms = (_lc_time.perf_counter() - _lc_round_t0) * 1000

            # FEAT-397: build this round's usage and accumulate. Rounds where
            # the provider reported no usage are skipped (accumulator
            # untouched); the round event still fires with usage=None.
            _lc_round_raw_usage = result.get("usage") or None
            if _lc_round_raw_usage:
                _lc_round_usage = CompletionUsage.from_claude(_lc_round_raw_usage)
                _lc_accumulated_usage = (
                    _lc_round_usage if _lc_accumulated_usage is None else _lc_accumulated_usage + _lc_round_usage
                )
            else:
                _lc_round_usage = None

            # Check if Claude wants to use a tool
            if result.get("stop_reason") == "tool_use":
                tool_results = []
                found_new_tools = False
                _lc_round_tool_names = []

                for content_block in result["content"]:
                    if content_block["type"] == "tool_use":
                        tool_name = content_block["name"]
                        tool_input = content_block["input"]
                        tool_id = content_block["id"]

                        # Create ToolCall object and execute
                        tc = ToolCall(id=tool_id, name=tool_name, arguments=tool_input)

                        try:
                            start_time = time.time()
                            tool_result = await self._execute_tool(tool_name, tool_input)
                            execution_time = time.time() - start_time

                            # Lazy Loading Check
                            if lazy_loading and tool_name == "search_tools":
                                new_tools = self._check_new_tools(tool_name, str(tool_result))
                                if new_tools:
                                    for nt in new_tools:
                                        if nt not in active_tool_names:
                                            active_tool_names.add(nt)
                                            found_new_tools = True

                            tc.result = tool_result
                            tc.execution_time = execution_time

                            tool_results.append(
                                {"type": "tool_result", "tool_use_id": tool_id, "content": str(tool_result)}
                            )
                        except Exception as e:
                            from parrot.core.exceptions import HumanInteractionInterrupt

                            from parrot.human.journal import HitlAuditUnavailable

                            if isinstance(e, HitlAuditUnavailable):
                                raise

                            if isinstance(e, HumanInteractionInterrupt):
                                e.session_id = current_session_id.get()
                                # We MUST append the assistant's tool-use message so it is in the history when resuming
                                e.messages = messages + [{"role": "assistant", "content": result["content"]}]
                                e.tool_call_id = tool_id
                                e.agent_name = model
                                raise

                            tc.error = str(e)
                            tool_results.append(
                                {"type": "tool_result", "tool_use_id": tool_id, "is_error": True, "content": str(e)}
                            )

                        all_tool_calls.append(tc)
                        _lc_round_tool_names.append(tool_name)

                # Update available tools if new ones found
                if lazy_loading and found_new_tools:
                    payload["tools"] = self._prepare_tools(filter_names=list(active_tool_names))

                # FEAT-397: emit ClientRoundEvent after tool execution for this round
                self._emit_round_event(
                    _lc_tc,
                    client_name=self._telemetry_client_name,
                    model=round_fallback["to"] if round_fallback else model,
                    round_number=_lc_round_number,
                    usage=_lc_round_usage,
                    raw_usage=_lc_round_raw_usage,
                    tool_calls=_lc_round_tool_names,
                    duration_ms=_lc_round_duration_ms,
                )

                # Add tool results and continue conversation
                messages.append({"role": "assistant", "content": result["content"]})
                messages.append({"role": "user", "content": tool_results})
                payload["messages"] = messages
            else:
                # No more tool calls, assistant response final
                messages.append({"role": "assistant", "content": result["content"]})
                break

        # Handle structured output
        final_output = None
        if structured_output:
            # Extract text content from Claude's response
            text_content = "".join(
                content_block["text"] for content_block in result["content"] if content_block["type"] == "text"
            )
            try:
                # Known-truncated output must not reach a custom parser either.
                self._raise_if_refused(result, model=payload["model"])
                self._raise_if_truncated(result.get("stop_reason"))
                if output_config.custom_parser:
                    final_output = await output_config.custom_parser(text_content)
                final_output = await self._parse_structured_output(
                    text_content,
                    output_config,
                    finish_reason=result.get("stop_reason"),
                )
            except InvokeError:
                raise
            except Exception:
                final_output = text_content

        # FEAT-524: no memory write here — AbstractBot.save_conversation_turn
        # is the single writer and records the turn from the returned AIMessage.

        # Create AIMessage using factory
        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=original_prompt,
            model=payload["model"] if used_fallback else model,
            user_id=current_user_id.get(),
            session_id=current_session_id.get(),
            turn_id=turn_id,
            structured_output=final_output,
            tool_calls=all_tool_calls,
        )

        self._annotate_response(ai_message, result, requested_model=payload["model"])
        if served_fallback is not None:
            ai_message.metadata["refusal_fallback"] = served_fallback

        # FEAT-397: replace the last-round-only usage with the accumulated
        # multi-round total. For single-round calls (no tool use), the
        # accumulated total equals the last (only) round's usage, so this
        # is a no-op for existing single-round behavior.
        if _lc_accumulated_usage is not None:
            if _lc_round_number > 1:
                _lc_accumulated_usage.extra_usage["rounds"] = _lc_round_number
            ai_message.usage = _lc_accumulated_usage

        # Add fallback metadata if fallback was used
        if used_fallback:
            if not hasattr(ai_message, "metadata") or ai_message.metadata is None:
                ai_message.metadata = {}
            ai_message.metadata["used_fallback_model"] = True
            ai_message.metadata["original_model"] = model
            ai_message.metadata["fallback_model"] = self._fallback_model

        # FEAT-176: lifecycle event — AfterClientCallEvent
        _lc_usage = getattr(ai_message, "usage", None)
        _lc_duration_ms = (_lc_time.perf_counter() - _lc_t0) * 1000
        if ai_message.response_time is None:
            ai_message.response_time = _lc_duration_ms / 1000
        await self._emit_after_call(
            _lc_tc,
            client_name=self._telemetry_client_name,
            model=ai_message.model if round_fallback else model,
            duration_ms=_lc_duration_ms,
            input_tokens=getattr(_lc_usage, "input_tokens", None) if _lc_usage else None,
            output_tokens=getattr(_lc_usage, "output_tokens", None) if _lc_usage else None,
            finish_reason=getattr(ai_message, "stop_reason", None),
            usage=_lc_usage,
        )
        return ai_message

    @request_scoped_tools
    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any], tools: list | None = None) -> AIMessage:
        """Resume a suspended model execution.

        ``tools`` re-supplies the per-call tools of the suspended ``ask()``; they are not kept across the pause.


        Args:
            session_id: The session ID
            user_input: The user's input to inject as tool result
            state: The suspended state containing messages and tool_call_id

        Returns:
            AIMessage: The response from the LLM
        """
        await self._ensure_client()

        messages = state["messages"]
        tool_call_id = state["tool_call_id"]
        # Preserve agent_name semantics; translate result through backend.
        model = self._backend.translate_model(state.get("agent_name", self.model or self.default_model))

        # Inject user input as tool result
        messages.append(
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_call_id, "content": user_input}]}
        )

        # Track tools used in this continuation
        all_tool_calls = []
        turn_id = str(uuid.uuid4())

        payload = {
            "model": model,
            "max_tokens": self._resolve_max_tokens(),
            "temperature": self.temperature,
            "messages": messages,
            "tools": self._prepare_tools(),
        }

        # Handle tool calls in a loop
        while True:
            response = await self._sdk_create(payload)
            result = response.model_dump()
            result["content"] = self._replayable_content(result.get("content", []))

            if result.get("stop_reason") == "tool_use":
                tool_results = []

                for content_block in result["content"]:
                    if content_block["type"] == "tool_use":
                        tool_name = content_block["name"]
                        tool_input = content_block["input"]
                        tool_id = content_block["id"]

                        tc = ToolCall(id=tool_id, name=tool_name, arguments=tool_input)

                        try:
                            start_time = time.time()
                            tool_result = await self._execute_tool(tool_name, tool_input)
                            tc.result = tool_result
                            tc.execution_time = time.time() - start_time

                            tool_results.append(
                                {"type": "tool_result", "tool_use_id": tool_id, "content": str(tool_result)}
                            )
                        except Exception as e:
                            from parrot.core.exceptions import HumanInteractionInterrupt

                            from parrot.human.journal import HitlAuditUnavailable

                            if isinstance(e, HitlAuditUnavailable):
                                raise

                            if isinstance(e, HumanInteractionInterrupt):
                                e.session_id = session_id
                                e.messages = messages + [{"role": "assistant", "content": result["content"]}]
                                e.tool_call_id = tool_id
                                e.agent_name = model
                                raise

                            tc.error = str(e)
                            tool_results.append(
                                {"type": "tool_result", "tool_use_id": tool_id, "is_error": True, "content": str(e)}
                            )

                        all_tool_calls.append(tc)

                messages.append({"role": "assistant", "content": result["content"]})
                messages.append({"role": "user", "content": tool_results})
                payload["messages"] = messages
            else:
                messages.append({"role": "assistant", "content": result["content"]})
                break

        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text="[Resumed Conversation]",
            model=model,
            user_id="unknown",
            session_id=session_id,
            turn_id=turn_id,
            tool_calls=all_tool_calls,
        )
        return self._annotate_response(ai_message, result, requested_model=model)

    @request_scoped_tools
    async def ask_stream(
        self,
        prompt: str,
        model: Union[ClaudeModel, str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        system_prompt: Optional[str] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        retry_config: Optional[StreamingRetryConfig] = None,
        on_max_tokens: Optional[str] = "retry",  # "retry", "notify", "ignore"
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: bool = True,
        deep_research: bool = False,
        agent_config: Optional[Dict[str, Any]] = None,
        lazy_loading: bool = False,
        context_1m: bool = False,
        **kwargs,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream Claude's response with tool-use support.

        Yields successive string chunks of the response followed by a single
        final :class:`~parrot.models.responses.AIMessage` with full metadata
        (usage, stop_reason, model, turn_id).

        When the model requests a tool during streaming, the tool is executed
        between streaming rounds: text from the current round is yielded as
        it arrives, then the tool executes (a brief pause the caller sees as
        a gap between chunks), and a new streaming round begins with the
        tool result injected into the conversation.  This mirrors the
        ``while True`` tool loop in :meth:`ask`.

        Args:
            history: Already-rendered conversation history supplied by the
                owning bot (FEAT-524).
            use_tools: Whether to include tool definitions and run the
                streaming tool-call loop.  Defaults to ``True``.
            deep_research: If True, use enhanced system prompt for thorough research
            agent_config: Optional configuration (not used, for interface compatibility)
        """
        await self._ensure_client()

        # Generate unique turn ID for tracking
        turn_id = str(uuid.uuid4())
        original_prompt = prompt

        # Default retry configuration
        if retry_config is None:
            retry_config = StreamingRetryConfig()

        messages = self._build_messages(prompt, files, history)

        # Enhance system prompt for deep research mode
        if deep_research:
            research_prompt = self._get_deep_research_system_prompt()
            # FEAT-181: guard against List[CacheableSegment] + string concatenation
            _sp = self._resolve_system_prompt(system_prompt) if isinstance(system_prompt, list) else system_prompt
            system_prompt = f"{_sp}\n\n{research_prompt}" if _sp else research_prompt
            self.logger.info("Deep research mode enabled for streaming")

        # FIX-5: resolve model BEFORE computing _lc_model_s so that lifecycle
        # events log the actual Bedrock ID sent to the API, not the public alias.
        model = self._resolve_model(model)

        # FEAT-176: lifecycle event — BeforeClientCallEvent for stream
        import time as _lc_time_s

        _lc_model_s = model  # already resolved via _resolve_model above
        _lc_tc_s = self._emit_before_call(
            client_name=self._telemetry_client_name,
            model=_lc_model_s or "",
            temperature=temperature if temperature is not None else self.temperature,
            system_prompt=self._resolve_system_prompt(system_prompt),
            has_tools=bool(self.tools or self._current_request_tools()) and use_tools,
            parent_trace=None,
        )
        _lc_t0_s = _lc_time_s.perf_counter()
        _lc_has_chunk_subs = self.events.has_subscribers(ClientStreamChunkEvent)
        _lc_chunk_idx = 0

        # Ensure max_tokens is never None (SDK multiplies it for timeout calc)
        current_max_tokens = self._resolve_max_tokens(max_tokens)
        retry_count = 0
        assistant_content = ""
        final_message = None
        served_fallback = None
        round_fallback = None
        all_tool_calls: List[ToolCall] = []
        _max_tool_rounds = 25  # safety cap, same depth as ask()

        while retry_count <= retry_config.max_retries:
            try:
                payload = {
                    "model": model,
                    "max_tokens": current_max_tokens,
                    "temperature": temperature or self.temperature,
                    "messages": messages,
                }

                if system_prompt:
                    if isinstance(system_prompt, list):
                        # FEAT-181: List of CacheableSegments — translate to cache blocks.
                        payload = self._apply_cache_hints(payload, system_prompt)
                    else:
                        payload["system"] = system_prompt

                if context_1m:
                    payload["betas"] = ["context-1m-2025-08-07"]

                if use_tools:
                    payload["tools"] = self._prepare_tools()

                assistant_content = ""
                max_tokens_reached = False
                stop_reason = None

                try:
                    # ── Streaming tool-call loop ──────────────────────
                    # Each round streams text via text_stream, then checks
                    # if the model stopped with stop_reason="tool_use".
                    # If so, tools are executed between rounds and the
                    # conversation continues with a new stream.
                    for _tool_round in range(_max_tool_rounds):
                        round_text = ""
                        async with self._sdk_stream(payload) as stream:
                            async for text in stream.text_stream:
                                round_text += text
                                assistant_content += text
                                # FEAT-176: per-chunk event (short-circuited when no subscribers)
                                if _lc_has_chunk_subs:
                                    await self.events.emit(
                                        ClientStreamChunkEvent(
                                            trace_context=_lc_tc_s,
                                            client_name=self._telemetry_client_name,
                                            model=_lc_model_s or "",
                                            chunk_index=_lc_chunk_idx,
                                            chunk_size_bytes=len(text.encode("utf-8")),
                                            source_type="client",
                                            source_name="anthropic",
                                        )
                                    )
                                    _lc_chunk_idx += 1
                                yield text

                            # Get the final message to check stop reason
                            final_message = await stream.get_final_message()
                            stop_reason = final_message.stop_reason
                            round_fallback = self._fallback_details(final_message, payload["model"])
                            served_fallback = round_fallback or served_fallback

                        if stop_reason == "tool_use" and use_tools:
                            # Extract tool-use blocks from the final message
                            result_content = self._replayable_content(final_message.model_dump().get("content", []))
                            tool_results = []

                            for content_block in result_content:
                                if content_block.get("type") == "tool_use":
                                    tool_name = content_block["name"]
                                    tool_input = content_block["input"]
                                    tool_id = content_block["id"]

                                    tc = ToolCall(
                                        id=tool_id,
                                        name=tool_name,
                                        arguments=tool_input,
                                    )
                                    try:
                                        start_time = time.time()
                                        tool_result = await self._execute_tool(tool_name, tool_input)
                                        tc.result = tool_result
                                        tc.execution_time = time.time() - start_time
                                        tool_results.append(
                                            {
                                                "type": "tool_result",
                                                "tool_use_id": tool_id,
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
                                            e.messages = messages + [{"role": "assistant", "content": result_content}]
                                            e.tool_call_id = tool_id
                                            e.agent_name = model
                                            raise
                                        tc.error = str(e)
                                        tool_results.append(
                                            {
                                                "type": "tool_result",
                                                "tool_use_id": tool_id,
                                                "is_error": True,
                                                "content": str(e),
                                            }
                                        )
                                    all_tool_calls.append(tc)

                            # Append assistant turn + tool results, loop.
                            messages.append({"role": "assistant", "content": result_content})
                            messages.append({"role": "user", "content": tool_results})
                            payload["messages"] = messages
                        else:
                            # Not a tool-use stop — done streaming.
                            if stop_reason == "max_tokens":
                                max_tokens_reached = True
                            break

                except Exception as e:
                    # Handle rate limits and server errors
                    error_str = str(e).lower()
                    if "429" in error_str or "rate limit" in error_str:
                        if retry_config.retry_on_rate_limit and retry_count < retry_config.max_retries:
                            yield f"\n\n⚠️ **Rate limited (attempt {retry_count + 1}). Retrying...**\n\n"
                            retry_count += 1
                            await self._wait_with_backoff(retry_count, retry_config)
                            continue
                        else:
                            yield "\n\n❌ **Rate limit exceeded. Max retries reached.**\n"
                            break
                    elif "5" in error_str[:3]:  # 5xx errors
                        if retry_config.retry_on_server_error and retry_count < retry_config.max_retries:
                            yield f"\n\n⚠️ **Server error (attempt {retry_count + 1}). Retrying...**\n\n"
                            retry_count += 1
                            await self._wait_with_backoff(retry_count, retry_config)
                            continue
                        else:
                            yield "\n\n❌ **Server error. Max retries reached.**\n"
                            break
                    else:
                        await self._emit_failed_call_safe(
                            _lc_tc_s,
                            self._telemetry_client_name,
                            model,
                            _lc_t0_s,
                            e,
                        )
                        raise
                # Check if we reached max tokens
                if max_tokens_reached:
                    if on_max_tokens == "notify":
                        yield f"\n\n⚠️ **Response truncated due to token limit ({current_max_tokens} tokens). The response may be incomplete.**\n"
                    elif on_max_tokens == "retry" and retry_config.auto_retry_on_max_tokens:
                        if retry_count < retry_config.max_retries:
                            # Increase token limit for retry
                            new_max_tokens = int(current_max_tokens * retry_config.token_increase_factor)

                            # Notify user about retry
                            yield f"\n\n🔄 **Response reached token limit ({current_max_tokens}). Retrying with increased limit ({new_max_tokens})...**\n\n"

                            current_max_tokens = new_max_tokens
                            retry_count += 1

                            # Wait before retry
                            await self._wait_with_backoff(retry_count, retry_config)
                            continue
                        else:
                            # Max retries reached
                            yield "\n\n❌ **Maximum retries reached. Response may be incomplete due to token limits.**\n"
                    elif on_max_tokens == "ignore":
                        continue  # Just ignore and yield what we have
                # If we get here, streaming completed successfully
                break
            except Exception as e:
                if retry_count < retry_config.max_retries:
                    error_msg = f"\n\n⚠️ **Streaming error (attempt {retry_count + 1}): {str(e)}. Retrying...**\n\n"
                    yield error_msg

                    retry_count += 1
                    await self._wait_with_backoff(retry_count, retry_config)
                    continue
                else:
                    # Max retries reached, yield error and break
                    yield f"\n\n❌ **Streaming failed after {retry_config.max_retries} retries: {str(e)}**\n"
                    break

        # Yield final AIMessage with full metadata
        if final_message is not None:
            ai_message = AIMessageFactory.from_claude(
                response=final_message.model_dump(),
                input_text=original_prompt,
                model=model,
                user_id=current_user_id.get(),
                session_id=current_session_id.get(),
                turn_id=turn_id,
                tool_calls=all_tool_calls,
            )
            self._annotate_response(ai_message, final_message, requested_model=payload["model"])
            if served_fallback is not None:
                ai_message.metadata["refusal_fallback"] = served_fallback
        else:
            ai_message = AIMessage(
                input=original_prompt,
                output=assistant_content,
                response=assistant_content,
                model=model,
                provider="claude",
                usage=CompletionUsage(
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                ),
                user_id=current_user_id.get(),
                session_id=current_session_id.get(),
                turn_id=turn_id,
                tool_calls=all_tool_calls,
            )
        # FEAT-524: the client no longer writes a turn here. The bot persists
        # the round after the stream completes — including the partial-text
        # case, which it handles in BaseBot.ask_stream's error path.

        # FEAT-176: lifecycle event — AfterClientCallEvent for stream
        _lc_stream_usage = getattr(ai_message, "usage", None)
        await self._emit_after_call(
            _lc_tc_s,
            client_name=self._telemetry_client_name,
            model=ai_message.model if round_fallback else (_lc_model_s or ""),
            duration_ms=(_lc_time_s.perf_counter() - _lc_t0_s) * 1000,
            input_tokens=getattr(_lc_stream_usage, "input_tokens", None) if _lc_stream_usage else None,
            output_tokens=getattr(_lc_stream_usage, "output_tokens", None) if _lc_stream_usage else None,
            finish_reason=getattr(ai_message, "stop_reason", None),
            usage=_lc_stream_usage,
        )
        yield ai_message

    async def batch_ask(self, requests: List[BatchRequest], context_1m: bool = False) -> List[AIMessage]:
        """Process multiple requests through the Message Batches API.

        Args:
            requests: Batch requests, each with a ``custom_id`` and Messages params.
            context_1m: Create the batch with the 1M-context beta flag.

        Returns:
            One item per result line, in the order the API returns them (not
            necessarily request order). A succeeded request becomes an
            ``AIMessage`` whose ``metadata["custom_id"]`` names its request; an
            errored, canceled or expired request is returned as the dumped
            ``MessageBatchIndividualResponse`` dict.
        """
        await self._ensure_client()

        dropped_keys = sorted({key for req in requests for key in req.params if key in BETA_PAYLOAD_KEYS})
        if dropped_keys:
            self.logger.warning(
                "AnthropicClient: batch_ask dropped beta-only request params: %s", ", ".join(dropped_keys)
            )

        # Prepare batch payload in correct format
        batch_payload = {
            "requests": [
                {
                    "custom_id": req.custom_id,
                    "params": self._sanitize_payload_for_model(
                        {key: value for key, value in req.params.items() if key not in BETA_PAYLOAD_KEYS}
                    ),
                }
                for req in requests
            ]
        }

        # Create batch using the beta envelope for the 1M context feature.
        beta = getattr(self.client, "beta", None)
        if context_1m and beta is not None:
            batch = await beta.messages.batches.create(
                betas=["context-1m-2025-08-07"],
                **batch_payload,
            )
        else:
            if context_1m:
                self.logger.warning(
                    "AnthropicClient: context_1m requires a beta SDK namespace; using stable batches without beta flags."
                )
            batch = await self.client.messages.batches.create(**batch_payload)
        batch_id = batch.id

        # Poll for completion
        while True:
            batch_status = await self.client.messages.batches.retrieve(batch_id)

            if batch_status.processing_status == "ended":
                break
            elif batch_status.processing_status in ["failed", "canceled"]:
                raise RuntimeError(f"Batch processing failed: {batch_status}")

            await asyncio.sleep(5)  # Wait 5 seconds before polling again

        if not batch_status.results_url:
            raise RuntimeError("No results URL provided in batch status")

        # The SDK downloads the results file with the client's own credentials and
        # decodes each JSONL line as a MessageBatchIndividualResponse
        # ({"custom_id": ..., "result": {"type": "succeeded", "message": {...}}}).
        results = []
        async for entry in await self.client.messages.batches.results(batch_id):
            result = entry.result
            if result.type == "succeeded":
                claude_response = result.message.model_dump()
                ai_message = AIMessageFactory.from_claude(
                    response=claude_response,
                    input_text="Batch request",
                    model=claude_response.get("model") or "unknown",
                    turn_id=str(uuid.uuid4()),
                )
                ai_message.metadata["custom_id"] = entry.custom_id
                results.append(self._annotate_response(ai_message, claude_response))
            else:
                # Errored, canceled and expired requests carry no Message.
                self.logger.warning(
                    "AnthropicClient: batch request %s did not succeed (%s)", entry.custom_id, result.type
                )
                results.append(entry.model_dump())

        return results

    def _encode_image_for_claude(self, image: Union[Path, bytes, "Image.Image"]) -> Dict[str, Any]:
        """Encode image for Claude's vision API."""
        try:
            from PIL import Image
        except ImportError as exc:
            raise ImportError(
                "Image methods on AnthropicClient require Pillow. " "Install with: pip install Pillow"
            ) from exc

        if isinstance(image, Path):
            if not image.exists():
                raise FileNotFoundError(f"Image file not found: {image}")

            # Get mime type
            mime_type, _ = mimetypes.guess_type(str(image))
            if not mime_type or not mime_type.startswith("image/"):
                mime_type = "image/jpeg"  # Default fallback

            # Read and encode the file
            with open(image, "rb") as f:
                encoded_data = base64.b64encode(f.read()).decode("utf-8")

        elif isinstance(image, bytes):
            # Handle raw bytes
            mime_type = "image/jpeg"  # Default, could be improved with image format detection
            encoded_data = base64.b64encode(image).decode("utf-8")

        elif isinstance(image, Image.Image):
            # Handle PIL Image object
            buffer = io.BytesIO()
            # Save as JPEG by default (could be made configurable)
            image_format = "JPEG"
            if image.mode in ("RGBA", "LA", "P"):
                # Convert to RGB for JPEG compatibility
                image = image.convert("RGB")

            image.save(buffer, format=image_format)
            encoded_data = base64.b64encode(buffer.getvalue()).decode("utf-8")
            mime_type = f"image/{image_format.lower()}"

        else:
            raise ValueError("Image must be a Path, bytes, or PIL.Image object.")

        return {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": encoded_data}}

    async def ask_to_image(
        self,
        prompt: str,
        image: Union[Path, bytes, Image.Image],
        reference_images: Optional[List[Union[Path, bytes, Image.Image]]] = None,
        model: Union[ClaudeModel, str, None] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        structured_output: Union[type, StructuredOutputConfig] = None,
        count_objects: bool = False,
        history: Optional[Sequence[HistoryMessage]] = None,
        system_prompt: Optional[str] = None,
        context_1m: bool = False,
        no_memory: bool = False,
    ) -> AIMessage:
        """
        Ask Claude a question about an image, optionally with conversation history.

        Args:
            prompt (str): The question or prompt about the image.
            image (Union[Path, bytes, Image.Image]): The primary image to analyze.
            reference_images (Optional[List[Union[Path, bytes, Image.Image]]]):
                Optional reference images.
            model (Union[ClaudeModel, str, None]): The Claude model to use. Resolution
                order: explicit ``model`` → the client's configured model →
                ``self.default_model``.
            max_tokens (int): Maximum tokens for the response.
            temperature (float): Sampling temperature.
            structured_output (Union[type, StructuredOutputConfig]):
                Optional structured output format.
            count_objects (bool):
                Whether to count objects in the image (enables default JSON output).
            history: Already-rendered conversation history supplied by the
                owning bot (FEAT-524). Replayed before the image turn.
            system_prompt: Optional system prompt.
            context_1m: Enable the 1M-context beta.
            no_memory: When True, skip replaying ``history`` (the method never
                reads or writes conversation memory itself).

        Returns:
            AIMessage: The response from Claude about the image.
        """
        await self._ensure_client()

        # Generate unique turn ID for tracking
        turn_id = str(uuid.uuid4())
        original_prompt = prompt

        # FEAT-524: history arrives already rendered. _build_messages() is not
        # usable here because the current turn is an image payload assembled
        # below rather than a plain _prepare_messages() text turn — so only the
        # history half is formatted here, and the image turn is appended after.
        # FEAT-574: explicit model → client's configured model → client default. A method
        # default must never mask the caller's or the client's selection.
        model = model or self.model or self.default_model
        messages = self._format_history(() if no_memory else (history or ()))

        output_config = self._get_structured_config(structured_output)

        # Prepare the content for the current message
        content = []

        # Add the primary image first
        primary_image_content = self._encode_image_for_claude(image)
        content.append(primary_image_content)

        # Add reference images if provided
        if reference_images:
            for ref_image in reference_images:
                ref_image_content = self._encode_image_for_claude(ref_image)
                content.append(ref_image_content)

        # Add the text prompt last
        content.append({"type": "text", "text": prompt})

        # Create the new user message with image content
        new_message = {"role": "user", "content": content}

        # Replace the last message (which was just text) with our multimodal message
        if messages and messages[-1]["role"] == "user":
            messages[-1] = new_message
        else:
            messages.append(new_message)

        # Prepare the payload
        payload = {
            "model": self._resolve_model(model),
            "max_tokens": self._resolve_max_tokens(max_tokens),
            "temperature": temperature or self.temperature,
            "messages": messages,
        }

        if context_1m:
            payload["betas"] = ["context-1m-2025-08-07"]

        # Add system prompt for structured output
        if structured_output:
            structured_system_prompt = "You are a precise assistant that responds only with valid JSON when requested. When asked for structured output, respond with ONLY the JSON object, no additional text, explanations, or markdown formatting."
            if system_prompt:
                if isinstance(system_prompt, list):
                    # FEAT-181: Segments + structured output — append structured hint as non-cacheable block.
                    extra_block = {"type": "text", "text": structured_system_prompt}
                    blocks = self._segments_to_anthropic_blocks(system_prompt)
                    blocks.append(extra_block)
                    payload["system"] = blocks
                else:
                    payload["system"] = f"{system_prompt}\n\n{structured_system_prompt}"
            else:
                payload["system"] = structured_system_prompt
        elif system_prompt:
            if isinstance(system_prompt, list):
                # FEAT-181: List of CacheableSegments — translate to cache blocks.
                payload = self._apply_cache_hints(payload, system_prompt)
            else:
                payload["system"] = system_prompt

        if count_objects and not structured_output:
            # Import ObjectDetectionResult from models
            try:
                structured_output = ObjectDetectionResult
            except ImportError:
                # Fallback - define a simple structure if import fails
                class SimpleObjectDetection(BaseModel):
                    """Simple object detection result structure."""

                    analysis: str = Field(description="Detailed analysis of the image")
                    total_count: int = Field(description="Total number of objects detected")
                    objects: TypingList[str] = Field(default_factory=list, description="List of detected objects")

                structured_output = SimpleObjectDetection
            output_config = StructuredOutputConfig(output_type=structured_output, format=OutputFormat.JSON)

        # Note: Claude's vision models typically don't support tool calling
        # So we skip tool preparation for vision requests
        # Track tool calls (will likely be empty for vision requests)
        all_tool_calls = []

        # Make the API request using SDK
        response = await self._sdk_create(payload)
        result = response.model_dump()

        # Handle structured output
        final_output = None
        text_content = ""

        # Extract text content from Claude's response
        for content_block in result.get("content", []):
            if content_block.get("type") == "text":
                text_content += content_block.get("text", "")

        if structured_output:
            # A refusal must not degrade into an empty parsed answer.
            self._raise_if_refused(result, model=payload["model"])
            try:
                final_output = await self._parse_structured_output(
                    text_content,
                    output_config,
                    finish_reason=result.get("stop_reason"),
                )
            except InvokeError:
                raise
            except Exception:
                final_output = text_content
        else:
            final_output = text_content

        # Add assistant response to messages for conversation memory
        assistant_message = {"role": "assistant", "content": result["content"]}
        messages.append(assistant_message)

        # FEAT-524: no memory write — AbstractBot is the single writer.

        # Create AIMessage using factory
        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=f"[Image Analysis]: {original_prompt}",
            model=model.value if isinstance(model, ClaudeModel) else model,
            user_id=current_user_id.get(),
            session_id=current_session_id.get(),
            turn_id=turn_id,
            structured_output=final_output,
            tool_calls=all_tool_calls,
        )

        # Ensure text field is properly set for property access
        if not structured_output:
            ai_message.response = final_output

        return self._annotate_response(ai_message, result, requested_model=payload["model"])

    async def detect_objects(
        self,
        image: Union[str, Path, Image.Image],
        prompt: str,
        reference_images: Optional[List[Union[str, Path, Image.Image]]] = None,
        output_dir: Optional[Union[str, Path]] = None,
        *,
        model: Union[ClaudeModel, str, None] = None,
    ) -> List[Dict[str, Any]]:
        """Detect objects in an image, mirroring the Google client's contract.

        Args:
            image: Path (str or Path) or PIL image.
            prompt: Caller-supplied detection prompt (no built-in prompt text).
            reference_images: Optional reference images.
            output_dir: Created when given; nothing is written (no masks on Anthropic).
            model: Optional model; same resolution order as ``ask_to_image``.

        Returns:
            Dicts ``{"label", "box_2d": [x1, y1, x2, y2] in ORIGINAL-image pixels, "confidence",
            "mask_image": None, "overlay_image": None, **passthrough}``. ``[]`` when the
            answer cannot be parsed — never raises for a bad model answer.
        """
        from PIL import Image as _PILImage  # lazy: PIL is TYPE_CHECKING-only at module level

        if output_dir:
            await asyncio.to_thread(Path(output_dir).mkdir, parents=True, exist_ok=True)
        pil = await asyncio.to_thread(_PILImage.open, str(image)) if isinstance(image, (str, Path)) else image
        width, height = pil.size
        refs = [Path(r) if isinstance(r, str) else r for r in (reference_images or [])] or None
        full_prompt = (
            f"{prompt}\n\n"
            "Answer with a JSON object of the form "
            '{"objects": [{"label": "<name>", "confidence": <0.0-1.0>, '
            '"box_2d": [ymin, xmin, ymax, xmax]}]}. '
            "box_2d coordinates are integers normalised to 0-1000 relative to the primary image. "
            'Return {"objects": []} when nothing is found.'
        )
        try:
            message = await self.ask_to_image(
                prompt=full_prompt,
                image=pil,
                reference_images=refs,
                model=model,
                structured_output=_NormalizedObjectBoxes,
                no_memory=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - Google parity: bad answer ⇒ []
            self.logger.error("detect_objects failed: %s", exc)
            return []
        parsed = getattr(message, "structured_output", None)
        if not isinstance(parsed, _NormalizedObjectBoxes):
            self.logger.error("detect_objects: unparseable model answer")
            return []
        results: List[Dict[str, Any]] = []
        for obj in parsed.objects:
            box = obj.box_2d
            y0 = int(box[0] / 1000 * height)
            x0 = int(box[1] / 1000 * width)
            y1 = int(box[2] / 1000 * height)
            x1 = int(box[3] / 1000 * width)
            if y0 >= y1 or x0 >= x1:
                continue
            x0, x1 = max(0, min(x0, width)), max(0, min(x1, width))
            y0, y1 = max(0, min(y0, height)), max(0, min(y1, height))
            item: Dict[str, Any] = {
                "label": obj.label or "unknown",
                "box_2d": [x0, y0, x1, y1],
                "confidence": obj.confidence,
                "mask_image": None,
                "overlay_image": None,
            }
            for key, value in obj.model_dump().items():
                if key not in ("mask", "box_2d") and key not in item:
                    item[key] = value
            results.append(item)
        return results

    async def summarize_text(
        self,
        text: str,
        max_length: int = 500,
        min_length: int = 100,
        model: Union[ClaudeModel, str] = ClaudeModel.SONNET_5_5,
        temperature: Optional[float] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        context_1m: bool = False,
    ) -> AIMessage:
        """
        Generates a summary for a given text in a stateless manner.

        Args:
            text (str): The text content to summarize.
            max_length (int): The maximum desired character length for the summary.
            min_length (int): The minimum desired character length for the summary.
            model (Union[ClaudeModel, str]): The model to use.
            temperature (float): Sampling temperature for response generation.
            user_id (Optional[str]): Optional user identifier for tracking.
            session_id (Optional[str]): Optional session identifier for tracking.
        """
        await self._ensure_client()

        self.logger.info(f"Generating summary for text: '{text[:50]}...'")

        # Generate unique turn ID for tracking
        turn_id = str(uuid.uuid4())

        # Define the specific system prompt for summarization
        system_prompt = f"""Your job is to produce a final summary from the following text and identify the main theme.
- The summary should be concise and to the point.
- The summary should be no longer than {max_length} characters and no less than {min_length} characters.
- The summary should be in a single paragraph.
- Focus on the key information and main points.
- Write in clear, accessible language."""

        # Prepare the message for Claude
        messages = [{"role": "user", "content": [{"type": "text", "text": text}]}]

        payload = {
            "model": self._resolve_model(model),
            "max_tokens": self._resolve_max_tokens(),
            "temperature": temperature or self.temperature,
            "messages": messages,
            "system": system_prompt,
        }

        if context_1m:
            payload["betas"] = ["context-1m-2025-08-07"]

        # Make a stateless call to Claude using SDK
        response = await self._sdk_create(payload)
        result = response.model_dump()

        # Create AIMessage using factory
        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=text,
            model=model,
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
            structured_output=None,
            tool_calls=[],
        )

        return self._annotate_response(ai_message, result, requested_model=payload["model"])

    async def translate_text(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str] = None,
        model: Union[ClaudeModel, str] = ClaudeModel.SONNET_5_5,
        temperature: Optional[float] = 0.2,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        context_1m: bool = False,
    ) -> AIMessage:
        """
        Translates a given text from a source language to a target language.

        Args:
            text (str): The text content to translate.
            target_lang (str): The target language name or ISO code (e.g., 'Spanish', 'es', 'French', 'fr').
            source_lang (Optional[str]): The source language name or ISO code.
                If None, Claude will attempt to detect it.
            model (Union[ClaudeModel, str]): The model to use. Defaults to SONNET_5_5.
            temperature (float): Sampling temperature for response generation.
            user_id (Optional[str]): Optional user identifier for tracking.
            session_id (Optional[str]): Optional session identifier for tracking.
        """
        await self._ensure_client()

        self.logger.info(f"Translating text to '{target_lang}': '{text[:50]}...'")

        # Generate unique turn ID for tracking
        turn_id = str(uuid.uuid4())

        # Construct the system prompt for translation
        if source_lang:
            system_prompt = f"""You are a professional translator. Translate the following text from {source_lang} to {target_lang}.
Requirements:
- Provide only the translated text, without any additional comments or explanations
- Maintain the original meaning and tone
- Use natural, fluent language in the target language
- Preserve formatting if present (like line breaks, bullet points, etc.)
- If there are proper nouns or technical terms, keep them appropriate for the target language context"""  # noqa
        else:
            system_prompt = f"""You are a professional translator. First, detect the source language of the following text, then translate it to {target_lang}.
Requirements:
- Provide only the translated text, without any additional comments or explanations
- Maintain the original meaning and tone
- Use natural, fluent language in the target language
- Preserve formatting if present (like line breaks, bullet points, etc.)
- If there are proper nouns or technical terms, keep them appropriate for the target language context"""  # noqa

        # Prepare the message for Claude
        messages = [{"role": "user", "content": [{"type": "text", "text": text}]}]

        payload = {
            "model": self._resolve_model(model),
            "max_tokens": self._resolve_max_tokens(),
            "temperature": temperature,
            "messages": messages,
            "system": system_prompt,
        }

        if context_1m:
            payload["betas"] = ["context-1m-2025-08-07"]

        # Make a stateless call to Claude using SDK
        response = await self._sdk_create(payload)
        result = response.model_dump()

        # Create AIMessage using factory
        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=text,
            model=model,
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
            structured_output=None,
            tool_calls=[],
        )

        return self._annotate_response(ai_message, result, requested_model=payload["model"])

    # Additional helper methods you might want to add

    async def extract_key_points(
        self,
        text: str,
        num_points: int = 5,
        model: Union[ClaudeModel, str] = ClaudeModel.SONNET_5_5,
        temperature: Optional[float] = 0.3,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        context_1m: bool = False,
    ) -> AIMessage:
        """
        Extract key points from a given text.

        Args:
            text (str): The text content to analyze.
            num_points (int): The number of key points to extract.
            model (Union[ClaudeModel, str]): The model to use.
            temperature (float): Sampling temperature for response generation.
            user_id (Optional[str]): Optional user identifier for tracking.
            session_id (Optional[str]): Optional session identifier for tracking.
        """
        await self._ensure_client()

        turn_id = str(uuid.uuid4())

        system_prompt = f"""Extract the {num_points} most important key points from the following text.
Requirements:
- Present each point as a clear, concise bullet point
- Focus on the main ideas and significant information
- Each point should be self-contained and meaningful
- Order points by importance (most important first)
- Use bullet points (•) to format the list"""

        messages = [{"role": "user", "content": [{"type": "text", "text": text}]}]

        payload = {
            "model": self._resolve_model(model),
            "max_tokens": self._resolve_max_tokens(),
            "temperature": temperature,
            "messages": messages,
            "system": system_prompt,
        }

        if context_1m:
            payload["betas"] = ["context-1m-2025-08-07"]

        response = await self._sdk_create(payload)
        result = response.model_dump()

        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=text,
            model=model,
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
            structured_output=None,
            tool_calls=[],
        )
        return self._annotate_response(ai_message, result, requested_model=payload["model"])

    async def analyze_sentiment(
        self,
        text: str,
        model: Union[ClaudeModel, str] = ClaudeModel.SONNET_5_5,
        temperature: Optional[float] = 0.1,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        use_structured: bool = False,
        context_1m: bool = False,
    ) -> AIMessage:
        """
        Analyze the sentiment of a given text.

        Args:
            text (str): The text content to analyze.
            model (Union[ClaudeModel, str]): The model to use.
            temperature (float): Sampling temperature for response generation.
            user_id (Optional[str]): Optional user identifier for tracking.
            session_id (Optional[str]): Optional session identifier for tracking.
        """
        await self._ensure_client()

        turn_id = str(uuid.uuid4())
        if use_structured:
            system_prompt = """You are a sentiment analysis expert.
Analyze the sentiment of the given text and respond with valid JSON matching this exact schema:
{
  "sentiment": "positive" | "negative" | "neutral" | "mixed",
  "confidence_level": 0.0-1.0,
  "emotional_indicators": ["word1", "phrase2", ...],
  "reason": "explanation of analysis"
}
Respond only with valid JSON, no additional text."""
        else:
            system_prompt = """
Analyze the sentiment of the following text and provide a structured response.
Your response should include:
1. Overall sentiment (Positive, Negative, Neutral, or Mixed)
2. Confidence level (High, Medium, Low)
3. Key emotional indicators found in the text
4. Brief explanation of your analysis
Format your response clearly with these sections.
            """

        messages = [{"role": "user", "content": [{"type": "text", "text": text}]}]

        payload = {
            "model": self._resolve_model(model),
            "max_tokens": self._resolve_max_tokens(),
            "temperature": temperature,
            "messages": messages,
            "system": system_prompt,
        }

        if context_1m:
            payload["betas"] = ["context-1m-2025-08-07"]

        response = await self._sdk_create(payload)
        result = response.model_dump()
        if use_structured:
            self._raise_if_refused(result, model=payload["model"])
        structured_output = SentimentAnalysis if use_structured else None
        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=f"Review: {text[:100]}...",  # Changed from 'text' to f"Review: {text[:100]}..."
            model=model,
            user_id=user_id,  # Kept user_id
            session_id=session_id,  # Kept session_id
            turn_id=turn_id,  # Kept turn_id
            structured_output=structured_output,  # Kept structured_output
            tool_calls=[],
        )
        return self._annotate_response(ai_message, result, requested_model=payload["model"])

    def _get_deep_research_system_prompt(self) -> str:
        """Generate a specialized system prompt for deep research mode.

        This prompt encourages thorough, methodical research with iterative refinement.
        """
        return """You are in DEEP RESEARCH mode. Your task is to conduct thorough, comprehensive research on the given topic.

Follow this methodology:
1. **Initial Analysis**: Break down the research question into key components
2. **Systematic Investigation**: Use available tools to gather information from multiple sources
3. **Critical Evaluation**: Assess the credibility and relevance of each source
4. **Synthesis**: Combine findings into a coherent, well-structured response
5. **Verification**: Cross-reference facts and verify claims when possible

Research Guidelines:
- Be comprehensive: explore multiple angles and perspectives
- Be critical: evaluate source quality and potential biases
- Be thorough: don't stop at surface-level information
- Be structured: organize findings logically
- Be accurate: cite sources and acknowledge uncertainty when appropriate

If tools are available, use them strategically to:
- Search for current information
- Verify facts across multiple sources
- Gather diverse perspectives
- Access specialized knowledge bases

Provide your final answer with:
- Clear, well-organized structure
- Supporting evidence for key claims
- Acknowledgment of limitations or gaps in available information
- Relevant citations or references when applicable"""

    async def analyze_product_review(
        self,
        review_text: str,
        product_id: str,
        product_name: str,
        model: Union[ClaudeModel, str] = ClaudeModel.SONNET_5_5,
        temperature: Optional[float] = 0.1,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> AIMessage:
        """
        Analyze a product review and extract structured information.

        Args:
            review_text (str): The product review text to analyze.
            product_id (str): Unique identifier for the product.
            product_name (str): Name of the product being reviewed.
            model (Union[ClaudeModel, str]): The model to use.
            temperature (float): Sampling temperature for response generation.
            user_id (Optional[str]): Optional user identifier for tracking.
            session_id (Optional[str]): Optional session identifier for tracking.
        """
        await self._ensure_client()

        turn_id = str(uuid.uuid4())

        system_prompt = f"""You are a product review analysis expert. Analyze the given product review and respond with valid JSON matching this exact schema:

    {{
    "product_id": "{product_id}",
    "product_name": "{product_name}",
    "review_text": "original review text",
    "rating": 0.0-5.0,
    "sentiment": "positive" | "negative" | "neutral",
    "key_features": ["feature1", "feature2", ...]
    }}

    Extract the rating based on the review content (estimate if not explicitly stated), determine sentiment, and identify key product features mentioned. Respond only with valid JSON, no additional text."""

        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Product ID: {product_id}\nProduct Name: {product_name}\nReview: {review_text}",
                    }
                ],
            }
        ]

        payload = {
            "model": self._resolve_model(model),
            "max_tokens": self._resolve_max_tokens(),
            "temperature": temperature,
            "messages": messages,
            "system": system_prompt,
        }

        response = await self._sdk_create(payload)
        result = response.model_dump()
        self._raise_if_refused(result, model=payload["model"])

        ai_message = AIMessageFactory.from_claude(
            response=result,
            input_text=review_text,
            model=model,
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
            structured_output=ProductReview,
            tool_calls=[],
        )
        return self._annotate_response(ai_message, result, requested_model=payload["model"])

    @request_scoped_tools
    async def invoke(
        self,
        prompt: str,
        *,
        output_type: Optional[type] = None,
        structured_output: Optional[StructuredOutputConfig] = None,
        model: Optional[str] = None,
        system_prompt: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: float = 0.0,
        use_tools: bool = False,
        tools: Optional[list] = None,
    ) -> InvokeResult:
        """Lightweight stateless invocation for AnthropicClient.

        Uses schema-in-system-prompt for structured output (Claude does not
        support native ``response_format`` JSON schema).  A single
        ``messages.create()`` call is made — no retry, no history, no
        prompt builder.

        Args:
            prompt: User prompt.
            output_type: Pydantic model or dataclass to parse the response into.
            structured_output: Full :class:`StructuredOutputConfig`; takes
                precedence over ``output_type``.
            model: Model override. Falls back to an explicitly selected
                ``self.model``, then ``_lightweight_model``.
            system_prompt: System prompt override.
            max_tokens: Maximum completion tokens.
            temperature: Sampling temperature.
            use_tools: Whether to inject registered tools.
            tools: Additional tool definitions.

        Returns:
            :class:`InvokeResult` with parsed output.

        Raises:
            :class:`InvokeError`: On provider errors.
        """
        try:
            resolved_prompt = self._resolve_invoke_system_prompt(system_prompt)
            config = self._build_invoke_structured_config(output_type, structured_output)
            resolved_model = self._resolve_invoke_model(model)
            max_tokens = self._resolve_max_tokens(max_tokens, resolved_model, for_invoke=True)

            # Claude: inject schema instruction into system prompt
            if config:
                resolved_prompt += "\n\n" + config.format_schema_instruction()

            messages = [{"role": "user", "content": prompt}]

            kwargs: Dict[str, Any] = {
                "model": resolved_model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": resolved_prompt,
                "messages": messages,
            }

            # Prepare tools if requested
            if use_tools:
                tool_defs = self._prepare_tools()
                if tool_defs:
                    kwargs["tools"] = tool_defs

            if not self.client:
                raise RuntimeError("AnthropicClient not initialised. Use async context manager.")

            response = await self._sdk_create(kwargs)
            fallback = self._fallback_details(response, resolved_model)
            served_model = fallback["to"] if fallback else resolved_model
            self._raise_if_refused(response, model=served_model)

            # Extract text from response content blocks
            raw_text = ""
            for block in response.content:
                if hasattr(block, "text"):
                    raw_text += block.text

            # Parse structured output
            output: Any = raw_text
            if config:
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

            usage_dict = {}
            if hasattr(response, "usage") and response.usage:
                usage_dict = response.usage.__dict__
            usage = CompletionUsage.from_claude(usage_dict)

            return self._build_invoke_result(output, output_type, served_model, usage, response)
        except InvokeError:
            raise
        except Exception as exc:
            raise self._handle_invoke_error(exc) from exc


# Backward compatibility alias
ClaudeClient = AnthropicClient
