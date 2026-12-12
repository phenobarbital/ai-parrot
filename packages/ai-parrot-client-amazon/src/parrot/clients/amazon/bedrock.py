"""Native AWS Bedrock Converse API client for AI-Parrot (FEAT-302, FEAT-315).

Implements :class:`BedrockConverseBase`, the model-family-agnostic Converse
API engine (session/client management, message/tool conversion, the
tool-use loop, streaming, guardrails, structured output, and credential
resolution), and :class:`BedrockConverseClient`, a thin
:class:`BedrockConverseBase` subclass that keeps the historical Claude/
Llama/Mistral-oriented public surface byte-compatible.

``BedrockConverseBase`` talks to the AWS Bedrock Runtime *Converse* API
directly via ``aioboto3`` — as opposed to
:class:`~parrot.clients.anthropic.AnthropicClient`'s ``backend="bedrock"``,
which routes through the Anthropic SDK's ``AsyncAnthropicBedrock`` transport
(FEAT-232) and is therefore limited to Claude models.

This module implements Spec Module 4 ("BedrockConverseClient — Core"):
session/client management, the Converse API tool-use loop, streaming,
``resume()``, and a lightweight ``invoke()``. Module 5 ("Advanced
Features", TASK-1746) adds extended thinking, prompt caching, schema-based
structured output, guardrails (``apply_guardrail_text()``), and the
``_invoke_native()`` fallback for models without ARN-versioned IDs.
Factory registration is Module 6 (TASK-1747).

FEAT-315 (TASK-1806) extracted the engine into ``BedrockConverseBase`` so
that :class:`~parrot.clients.amazon.nova.NovaClient` can inherit it directly
instead of delegating to a second internal client object, and fixed the
``aws_id`` credential-resolution bug described below.

See ``sdd/specs/bedrock-client-llm.spec.md`` and
``sdd/specs/novaclient-amazon-aws.spec.md`` for the full design.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence, Union

from ...memory.render import HistoryMessage
from parrot.observability.context import current_session_id, current_user_id
from ..base import AbstractClient, request_scoped_tools
from ...clients.budget_scope import TOKEN_BUDGET_STATE_KEY, current_budget_scope
from ...conf import (
    AWS_CREDENTIALS,
    AWS_REGION_NAME,
    BEDROCK_AWS_REGION,
    AWS_NOVA_API_KEY,
)
from ...core.events.lifecycle import TraceContext
from ...core.events.lifecycle.events import PromptCacheAppliedEvent, PromptCacheSkippedEvent
from ...core.exceptions import BudgetAccountingError, BudgetError, BudgetExhausted
from ...exceptions import InvokeError
from ...models.basic import CompletionUsage, ToolCall
from .budget import BedrockBudgetAdapter
from .models import translate as translate_bedrock_model, AmazonModel, RETIRED_MODELS
from ...models.responses import AIMessage, AIMessageFactory, InvokeResult
from ...models.outputs import StructuredOutputConfig
from ...tools.manager import ToolFormat

# Claude families requiring adaptive thinking also reject sampling parameters.
ADAPTIVE_THINKING_MODEL_FAMILIES: tuple[str, ...] = (
    "claude-fable-5",
    "claude-mythos-5",
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-haiku-5-5",
    "claude-opus-4-8",
    "claude-opus-4-7",
)

# Model families that REJECT sampling parameters. Bedrock
# answers a request carrying ``temperature``/``topP``/``topK`` for one of these
# with ``ValidationException: The model returned the following errors:
# `temperature` is deprecated for this model``. Matched as substrings because
# the resolved id carries a region prefix and may carry a ``-vN:0`` suffix
# (e.g. ``us.anthropic.claude-opus-5``). Older families (Opus/Sonnet 4.6 and
# down, Amazon Nova, third-party vendors) still accept sampling params.
NO_SAMPLING_MODEL_FAMILIES: tuple[str, ...] = (
    *ADAPTIVE_THINKING_MODEL_FAMILIES,
    # Ergo Converse rejects temperature, but does not use Claude adaptive thinking.
    "amazon.ergo-1.0",
    # Kimi K3 rejects temperature and topP on Converse only; bedrock-runtime's OpenAI route accepts temperature.
    "moonshotai.kimi-k3",
)


def rejects_sampling_params(model_id: str) -> bool:
    """Return True when *model_id* rejects sampling parameters.

    Args:
        model_id: A Bedrock model ID, already translated (it may carry a
            region prefix, a version suffix, or be a full ARN).

    Returns:
        ``True`` when ``temperature``/``topP``/``topK`` must be omitted from
        the request for this model.
    """
    return any(family in (model_id or "") for family in NO_SAMPLING_MODEL_FAMILIES)


def _requires_adaptive_thinking(model_id: str) -> bool:
    """Return True when *model_id* requires the ``"adaptive"`` thinking shape.

    FEAT-482 Module 3: the 2026-generation Claude families that reject
    legacy sampling parameters (see :func:`rejects_sampling_params`) also
    reject the legacy extended-thinking shape —
    ``additionalModelRequestFields.thinking = {"type": "enabled",
    "budget_tokens": N}`` — returning ``ValidationException`` / HTTP 400.
    They require ``{"type": "adaptive"}`` instead (confirmed against AWS's
    Bedrock Converse API documentation for Claude adaptive thinking,
    2026-08-31). Amazon Nova and older Anthropic families are unaffected
    and keep the ``budget_tokens`` shape byte-identically.

    Args:
        model_id: A Bedrock model ID, already translated (it may carry a
            region prefix, a version suffix, or be a full ARN).

    Returns:
        ``True`` when the ``"adaptive"`` thinking shape must be used
        instead of ``budget_tokens`` for this model.
    """
    return any(family in (model_id or "") for family in ADAPTIVE_THINKING_MODEL_FAMILIES)


# Model families whose Converse requests accept a ``cachePoint`` block. Other
# families reject the block, so it is only sent for these.
PROMPT_CACHE_MODEL_FAMILIES: tuple[str, ...] = (
    "anthropic.claude",
    "amazon.nova",
)

# Converse accepts at most this many cache checkpoints per request.
MAX_CACHE_POINTS = 4

_CACHE_POINT_BLOCK: Dict[str, Any] = {"cachePoint": {"type": "default"}}


def supports_prompt_cache(model_id: str) -> bool:
    """Return True when *model_id* accepts ``cachePoint`` blocks.

    Args:
        model_id: A Bedrock model ID, already translated (it may carry a
            region prefix, a version suffix, or be a full ARN).

    Returns:
        ``True`` when a ``cachePoint`` block may be sent to this model.
    """
    return any(family in (model_id or "") for family in PROMPT_CACHE_MODEL_FAMILIES)


@dataclass
class _AttemptHandle:
    """Per-attempt resolution helper returned by ``BedrockConverseBase._budgeted_attempt``."""

    client: Any
    reservation: Any = None
    ledger: Any = None
    adapter: Any = None
    route: str = "converse"
    done: bool = False

    async def settle(self, raw_usage: Any) -> None:
        """Reconcile the reservation from a raw provider usage payload (spec §2.2)."""
        if self.reservation is None or self.done:
            return
        self.done = True
        try:
            await self.ledger.settle(
                self.reservation.reservation_id, self.adapter.normalize_usage(raw_usage, route=self.route)
            )
        except BudgetAccountingError:
            await self.ledger.mark_uncertain(self.reservation.reservation_id, "missing_or_malformed_usage")

    async def uncertain(self, reason: str) -> None:
        """Retain the full admitted debit when the actual usage is unknown (spec §2.4)."""
        if self.reservation is None or self.done:
            return
        self.done = True
        await self.ledger.mark_uncertain(self.reservation.reservation_id, reason)

    async def release(self) -> None:
        """Release a reservation proven not to have been dispatched (spec §2.4)."""
        if self.reservation is None or self.done:
            return
        self.done = True
        await self.ledger.release_unspent(self.reservation.reservation_id)


class _StaticBedrockTokenProvider:
    """Serves a fixed Bedrock API key as a botocore auth token.

    Registered as a session's ``token_provider`` component so
    ``signature_version="bearer"`` resolves to the operator's configured
    key instead of falling through to SigV4 credentials. Deliberately
    minimal — botocore only requires ``load_token()``, and aiobotocore
    awaits ``get_frozen_token()``, so the latter is a coroutine here
    (botocore's own providers are sync; aiobotocore wraps them).

    Args:
        token: The Bedrock API key (bearer token, ``"ABSK..."``).
    """

    def __init__(self, token: str) -> None:
        from botocore.tokens import FrozenAuthToken

        self._frozen = FrozenAuthToken(token)

    def load_token(self, **kwargs: Any) -> _StaticBedrockTokenProvider:
        """Return self as the already-loaded token.

        Accept and ignore keywords supplied by botocore >= 1.40.61,
        including signing_name; older versions call without arguments.
        """
        return self

    async def get_frozen_token(self) -> Any:
        """Return the immutable token botocore's ``BearerAuth`` signs with."""
        return self._frozen


class BedrockConverseBase(AbstractClient):
    """Model-family-agnostic engine for AWS Bedrock's native Converse API.

    Carries everything that does NOT vary by model family: credential/
    region resolution, ``aioboto3`` session/client management, message and
    tool-schema conversion, the Converse tool-use loop, streaming,
    ``resume()``, ``invoke()``, guardrails, and structured output.

    Concrete subclasses (e.g. :class:`BedrockConverseClient`,
    :class:`~parrot.clients.amazon.nova.NovaClient`) set the family-specific class
    attributes (``client_type``, ``client_name``, ``_default_model``,
    ``_fallback_model``, ...) and inherit the rest verbatim — no
    delegation object, no reimplementation (spec ``novaclient-amazon-aws``
    §2/§3 Module 1).
    """

    # Per-call ``tools=`` are bound by @request_scoped_tools, never registered.
    supports_enforced_request_tools: bool = True

    # Converse rejects maxTokens above a model's own ceiling, and several
    # Bedrock-hosted models cap at 4096 — keep the pre-existing default rather
    # than the framework's 8192, and let callers raise it per-instance with
    # ``max_tokens=``.
    _default_max_tokens: int = 4096

    # FEAT-550: Bedrock Converse (and Nova text by inheritance) honours cumulative
    # question budgets on all four public text methods (spec §2.1 capability gate).
    budget_supported_methods = frozenset({"ask", "ask_stream", "resume", "invoke"})

    #: This client's default number of tool rounds per ask()/resume() call
    #: (FEAT-1015 §2). After this many executed tool rounds, a response that
    #: still requests tools is discarded and one tools-disabled synthesis turn
    #: is sent instead. ``ask_stream()`` has no limit (Non-Goals).
    max_iterations: int = 15

    def __init__(
        self,
        aws_id: Optional[str] = None,
        region: Optional[str] = None,
        profile: Optional[str] = None,
        region_prefix: Optional[str] = None,
        guardrail_id: Optional[str] = None,
        guardrail_version: Optional[str] = None,
        max_retries: int = 4,
        read_timeout: int = 120,
        aws_access_key: Optional[str] = None,
        aws_secret_key: Optional[str] = None,
        aws_session_token: Optional[str] = None,
        aws_bearer_token: Optional[str] = None,
        max_iterations: Optional[int] = None,
        **kwargs,
    ):
        """Initialise a Bedrock Converse API client.

        Args:
            aws_id: Optional ``AWS_CREDENTIALS`` profile name (spec
                ``novaclient-amazon-aws`` §1/§2.2). Resolution: kwarg →
                named profile in ``parrot.conf::AWS_CREDENTIALS`` (falls
                back to the ``'default'`` profile when the named profile is
                missing). No ``aws_id`` means no profile lookup at all — see
                ``aws_access_key``/``aws_bearer_token`` for what happens next.
            region: AWS region for the Bedrock Runtime endpoint. Resolution
                order: explicit kwarg → ``AWS_CREDENTIALS`` profile
                ``region_name`` → ``BEDROCK_AWS_REGION`` →
                ``AWS_REGION_NAME`` → ``"us-east-1"``.
            profile: Optional named AWS profile, passed to
                ``aioboto3.Session``.
            region_prefix: Cross-region inference-profile prefix (e.g.
                ``"us"``, ``"eu"``, ``"apac"``) applied by
                :func:`~parrot.clients.amazon.models.translate`.
            guardrail_id: Bedrock guardrail identifier. Stored for use by
                Module 5 (TASK-1746, Advanced Features); not yet applied to
                requests in this Core implementation.
            guardrail_version: Bedrock guardrail version. See
                ``guardrail_id``.
            max_retries: Max retry attempts for the underlying botocore
                client (adaptive retry mode).
            read_timeout: Socket read timeout (seconds) for the botocore
                client.
            aws_access_key: AWS access key ID. Resolution: kwarg → the
                ``aws_id`` profile's ``aws_key``/``aws_access_key_id``. No
                generic conf-wide fallback (removed — it silently picked up
                whatever AWS account was configured for unrelated services,
                e.g. S3, which may lack Bedrock permissions entirely).
            aws_secret_key: AWS secret access key. Same resolution order.
            aws_session_token: Optional STS session token. Same resolution
                order.
            aws_bearer_token: Bedrock API key (bearer token, ``"ABSK..."``
                prefix) — an alternative to the access/secret keypair.
                Resolution: kwarg → the ``aws_id`` profile's
                ``aws_bearer_token`` → ``AWS_NOVA_API_KEY`` (conf). Only
                consulted when no static access key resolves above (a
                caller providing both is assumed to want the access/secret
                keypair). When resolved, :meth:`get_client` exports it as
                ``AWS_BEARER_TOKEN_BEDROCK`` for botocore's own bearer-auth
                support (``botocore>=1.36``) to pick up — leave every
                resolution step ``None`` to instead rely on
                ``AWS_BEARER_TOKEN_BEDROCK`` already set in the process
                environment (the SDK's own default).
            max_iterations: Per-instance override of the class-level tool-round
                limit (FEAT-1015 §2). ``None`` keeps the class default (15);
                any other value must be an ``int >= 1`` — anything else raises
                ``ValueError`` at construction, before any request.
            **kwargs: Forwarded to
                :class:`~parrot.clients.base.AbstractClient`.
        """
        if max_iterations is not None:
            self.max_iterations = self._resolve_max_iterations(max_iterations)
        self._aws_id = aws_id
        # FEAT-315 (TASK-1806) fix: the previous implementation read
        # ``access_key``/``secret_key``/``session_token``/``region`` from
        # ``AWS_CREDENTIALS`` profiles — those keys are the BUG, not the
        # schema (real keys are ``aws_key``/``aws_secret``/``region_name``,
        # per ``interfaces/aws.py:52-64``) — and left the credential
        # attributes unbound entirely when the named profile was missing.
        # This canonical resolver always binds the four attributes, in the
        # priority order from spec §1 Goals: explicit kwargs → ``aws_id``
        # profile (fallback to 'default') → SDK chain (attributes may end
        # up ``None``, but are never unbound).
        #
        # When no ``aws_id`` is given, the resolver falls back to the
        # ``"bedrock"`` profile — a dedicated credential slot that reads
        # ``AWS_BEDROCK_KEY_ID``/``AWS_BEDROCK_SECRET_KEY`` (SigV4) and
        # carries ``AWS_NOVA_API_KEY`` as ``aws_bearer_token`` (bearer
        # fallback). This avoids silently picking up unrelated IAM keys
        # (S3/DynamoDB/monitoring) that may lack Bedrock permissions.
        credentials: Dict[str, Any] = {}
        if self._aws_id:
            credentials = AWS_CREDENTIALS.get(self._aws_id) or {}
            if not credentials:
                credentials = AWS_CREDENTIALS.get("default", {})
        else:
            credentials = AWS_CREDENTIALS.get("bedrock", {})
        self._aws_access_key = aws_access_key or credentials.get("aws_key") or credentials.get("aws_access_key_id")
        self._aws_secret_key = (
            aws_secret_key or credentials.get("aws_secret") or credentials.get("aws_secret_access_key")
        )
        self._aws_session_token = aws_session_token or credentials.get("aws_session_token")
        self._aws_bearer_token = None
        if not self._aws_access_key:
            self._aws_bearer_token = aws_bearer_token or credentials.get("aws_bearer_token") or AWS_NOVA_API_KEY
        self._region = region or credentials.get("region_name") or BEDROCK_AWS_REGION or AWS_REGION_NAME or "us-east-1"
        self._profile = profile
        self._region_prefix = region_prefix
        self._guardrail_id = guardrail_id
        self._guardrail_version = guardrail_version
        self._max_retries = max_retries
        self._read_timeout = read_timeout
        # Code-review fix (FEAT-302): AbstractClient.__init__ unconditionally
        # does ``self._fallback_model = kwargs.get('fallback_model', None)``,
        # which shadows this class's ``_fallback_model`` class attribute with
        # an instance attribute of ``None`` unless a caller explicitly passes
        # ``fallback_model=``. Without this, ``_should_use_fallback()`` (and
        # therefore the capacity-error retry path in ``ask()``) silently
        # never fires for a normally-constructed client. Pre-existing
        # base-class behavior (identically affects AnthropicClient) — worked
        # around here rather than in base.py to stay within this feature's
        # scope; callers can still override via an explicit ``fallback_model=``
        # kwarg, which ``setdefault`` will not clobber.
        kwargs.setdefault("fallback_model", self._fallback_model)
        super().__init__(**kwargs)

    # ------------------------------------------------------------------
    # Session & client management
    # ------------------------------------------------------------------

    async def get_client(self) -> Any:
        """Create and return an aioboto3 Bedrock Runtime client with the shared (adaptive) retry policy.

        ``aioboto3`` is imported lazily here so that importing this module
        does not require the optional ``bedrock-native`` extra (TASK-1747)
        to be installed until the client is actually used. The returned
        client is cached per event loop by
        :meth:`~parrot.clients.base.AbstractClient._ensure_client`.

        Returns:
            An ``aiobotocore`` Bedrock Runtime client instance.
        """
        return await self._build_client(no_retry=False)

    async def _build_client(self, *, no_retry: bool = False) -> Any:
        """Build an aioboto3 Bedrock Runtime client.

        Args:
            no_retry: When ``True``, build a request-local client with
                ``retries={"total_max_attempts": 1, "mode": "standard"}`` for
                budgeted attempts (FEAT-550 §2.4) instead of the shared
                client's adaptive retry policy — never mutating the shared
                client's config while concurrent calls are running.

        Returns:
            An ``aiobotocore`` Bedrock Runtime client instance.
        """
        import aioboto3
        from botocore.config import Config as BotoConfig

        session = aioboto3.Session(profile_name=self._profile) if self._profile else aioboto3.Session()

        retries = (
            {"total_max_attempts": 1, "mode": "standard"}
            if no_retry
            else {"max_attempts": self._max_retries, "mode": "adaptive"}
        )
        client_kwargs: Dict[str, Any] = {
            "region_name": self._region,
            "config": BotoConfig(
                retries=retries,
                read_timeout=self._read_timeout,
            ),
        }
        if self._aws_access_key and self._aws_secret_key:
            client_kwargs["aws_access_key_id"] = self._aws_access_key
            client_kwargs["aws_secret_access_key"] = self._aws_secret_key
            if self._aws_session_token:
                client_kwargs["aws_session_token"] = self._aws_session_token
        elif self._aws_bearer_token:
            # A configured Bedrock API key is AUTHORITATIVE: bind the token
            # to this session explicitly and pin the auth scheme to
            # ``bearer``, rather than exporting AWS_BEARER_TOKEN_BEDROCK and
            # hoping botocore prefers it.
            #
            # The env-var hand-off (the previous approach) silently lost
            # whenever SigV4 credentials were resolvable — and navconfig
            # itself exports AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY from
            # env/.env into os.environ, so botocore's credential chain
            # found them first and signed as that IAM identity. Every call
            # then failed with AccessDeniedException naming an identity the
            # operator never intended to use for Bedrock, while the
            # configured API key sat unused. It is also unsupported below
            # botocore 1.36 (this project pins 1.35.x), where reading
            # AWS_BEARER_TOKEN_* does not exist at all.
            #
            # ``signature_version="bearer"`` selects botocore's BearerAuth
            # (auth.AUTH_TYPE_MAPS), which takes its token from the
            # session's ``token_provider`` component — supported on both
            # 1.35.x and later.
            # ``_session`` is boto3/aioboto3's only handle on the underlying
            # botocore session — there is no public accessor.
            session._session.register_component("token_provider", _StaticBedrockTokenProvider(self._aws_bearer_token))
            client_kwargs["config"] = client_kwargs["config"].merge(BotoConfig(signature_version="bearer"))
            self.logger.debug(
                "Bedrock auth: using the configured API key (bearer); "
                "ambient SigV4 credentials, if any, are bypassed."
            )
        # else: no static keys or bearer token resolved from parrot config —
        # fall through to botocore's own default credential chain (env vars,
        # AWS_BEARER_TOKEN_BEDROCK if already exported, shared credentials
        # file, SSO, instance role, ...).

        client_ctx = session.client("bedrock-runtime", **client_kwargs)
        return await client_ctx.__aenter__()

    def _translate_model(self, model: Optional[str]) -> str:
        """Resolve a public/Bedrock model ID via ``bedrock_models.translate()``.

        Args:
            model: A public model ID, alias, or already Bedrock-shaped ID.

        Returns:
            The Bedrock model ID to send as ``modelId``.
        """
        raw = model or self.model or self.default_model
        return translate_bedrock_model(raw, self._region_prefix)

    def _is_capacity_error(self, error: Exception) -> bool:
        """Detect Bedrock throttling/capacity errors.

        Recognises both a real ``botocore.exceptions.ClientError`` (via its
        ``response["Error"]["Code"]`` shape) and the dynamically generated
        ``client.exceptions.ThrottlingException`` class (matched by class
        name, since it is not import-stable across botocore versions).
        """
        error_code = None
        response = getattr(error, "response", None)
        if isinstance(response, dict):
            error_code = response.get("Error", {}).get("Code")
        capacity_codes = (
            "ThrottlingException",
            "ServiceUnavailableException",
            "ModelNotReadyException",
            "ModelTimeoutException",
        )
        if error_code in capacity_codes or type(error).__name__ in capacity_codes:
            return True
        return super()._is_capacity_error(error)

    def _is_retryable_error(self, error: Exception) -> bool:
        """Errors botocore's own retry mode would have retried (FEAT-968).

        Under a ``retry_policy`` Bedrock uses the no-retry client, so the policy must cover at least what
        botocore retried: connection errors, connect/read timeouts, dropped connections and 5xx
        ``ClientError``s, plus the capacity errors. ``BudgetError`` / ``CancelledError`` are excluded by
        ``_retry_call`` itself.
        """
        from botocore.exceptions import (
            ConnectionClosedError,
            ConnectTimeoutError,
            EndpointConnectionError,
            ReadTimeoutError,
        )

        if isinstance(error, (EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError, ConnectionClosedError)):
            return True
        response = getattr(error, "response", None)
        if isinstance(response, dict):
            status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
            if isinstance(status, int) and status >= 500:
                return True
            if (response.get("Error") or {}).get("Code") == "InternalServerException":
                return True
        return self._is_capacity_error(error)

    # ------------------------------------------------------------------
    # Thin SDK wrappers (pattern: AnthropicClient._sdk_create/_sdk_stream)
    # ------------------------------------------------------------------

    def _get_budget_adapter(self) -> BedrockBudgetAdapter:
        """Lazily build the counting/normalization adapter (never on the no-budget path)."""
        adapter = getattr(self, "_budget_adapter", None)
        if adapter is None:
            adapter = self._budget_adapter = BedrockBudgetAdapter()
        return adapter

    async def _get_budgeted_client(self) -> Any:
        """Per-loop no-retry Runtime client for budgeted attempts (spec §2.4); cached alongside the shared client."""
        loop_id = id(asyncio.get_running_loop())
        cache = self.__dict__.setdefault("_budgeted_clients_by_loop", {})
        async with self._get_or_create_lock():
            client = cache.get(loop_id)
            if client is None:
                client = cache[loop_id] = await self._build_client(no_retry=True)
                self.logger.info("Bedrock: built no-retry budgeted client for loop %s", loop_id)
            return client

    @staticmethod
    def _budget_cap_slot(payload: Dict[str, Any], route: str) -> tuple:
        """Return ``(getter, setter)`` for the route's output-cap slot (Converse vs. native invoke)."""
        if route == "invoke_model":
            return payload.get("max_tokens"), lambda v: payload.__setitem__("max_tokens", v)
        inference_config = payload.setdefault("inferenceConfig", {})
        return inference_config.get("maxTokens"), lambda v: inference_config.__setitem__("maxTokens", v)

    @staticmethod
    def _partial_text_from_messages(bedrock_messages: List[Dict[str, Any]]) -> str:
        """Concatenate assistant 'text' blocks already accumulated (spec §2.3 partial_text)."""
        parts: List[str] = []
        for msg in bedrock_messages:
            if msg.get("role") != "assistant":
                continue
            for block in msg.get("content", []) or []:
                if isinstance(block, dict) and "text" in block:
                    parts.append(block["text"])
        return "".join(parts)

    def _resolve_max_iterations(self, max_iterations: Optional[int]) -> int:
        """Resolve the client default and reject non-positive integers and bool.

        Args:
            max_iterations: The per-call or constructor value; ``None`` falls
                back to the instance/class ``max_iterations`` attribute.

        Returns:
            The resolved tool-round limit (always an ``int >= 1`` on this
            client — the class default is never ``None``).

        Raises:
            ValueError: When the resolved value is a ``bool``, not an ``int``,
                or is less than 1 — before any request or lifecycle event.
        """
        resolved = self.max_iterations if max_iterations is None else max_iterations
        if isinstance(resolved, bool) or not isinstance(resolved, int) or resolved < 1:
            raise ValueError(
                f"max_iterations must be an int >= 1, got {resolved!r} ({type(resolved).__name__})"
            )
        return resolved

    def _round_limit_payload(
        self, payload: Dict[str, Any], *, all_tool_calls: List[ToolCall]
    ) -> Dict[str, Any]:
        """Build a copied tools-disabled request from executed evidence.

        Converse rejects a request that carries ``toolUse``/``toolResult``
        blocks without ``toolConfig``, so the synthesis turn reuses the
        token-budget finalization rewrite (FEAT-1015 §2): the payload as it
        stands after the last executed round is deep-copied, ``toolConfig``
        is removed, every tool block becomes text and the finalization
        instruction is appended. The caller's payload is never mutated.

        Args:
            payload: The request payload after the last executed round (the
                discarded over-limit response was never appended to it).
            all_tool_calls: Tool calls executed so far; successful ones are
                matched against rewritten ``toolUse`` blocks by id.

        Returns:
            A new payload dict produced by
            :meth:`BedrockBudgetAdapter.prepare_finalization`.
        """
        frame = {
            "payload": payload,
            "completed_tool_calls": [
                tc.model_dump() if hasattr(tc, "model_dump") else vars(tc)
                for tc in all_tool_calls
                if getattr(tc, "error", None) is None
            ],
            "pending_tool_calls": [],
            "answer_text": "",
        }
        return self._get_budget_adapter().prepare_finalization(frame)

    async def _finalize_budgeted(
        self,
        payload: Dict[str, Any],
        *,
        bedrock_messages: List[Dict[str, Any]],
        content_blocks: List[Dict[str, Any]],
        all_tool_calls: List[ToolCall],
        call_id: str,
        round_number: int,
        resolved_model: str,
        partial_text: str,
        stream: bool = False,
    ) -> Any:
        """Owner-only, one tools-disabled final attempt inside A_final (spec §2.3); raises BudgetExhausted with partial_text otherwise.

        Returns the Converse ``result`` dict (non-stream) or a
        ``(stream_iterator, handle)`` tuple (``stream=True`` — the caller
        settles at the metadata event using the returned handle).
        """
        scope = current_budget_scope()
        if scope is None or not scope.is_root:
            raise BudgetExhausted("child scope exhausted", report={"partial_text": partial_text})  # owner handles it
        if not scope.owner_designated:
            scope.designate_owner(call_id)  # direct client root is its own owner (spec §2.1)
        ledger = scope.ledger
        if not await ledger.claim_finalization(scope.owner_call_id):
            raise BudgetExhausted(
                "finalization already claimed or in-flight",
                operation_id=ledger.operation_id,
                report={**(await ledger.report()).model_dump(), "partial_text": partial_text},
            )
        frame = {
            "payload": payload,
            "completed_tool_calls": [
                tc.model_dump() if hasattr(tc, "model_dump") else vars(tc)
                for tc in all_tool_calls
                if getattr(tc, "error", None) is None
            ],
            "pending_tool_calls": [b["toolUse"] for b in content_blocks if isinstance(b, dict) and "toolUse" in b],
            "answer_text": partial_text,
        }
        final_payload = self._get_budget_adapter().prepare_finalization(frame)

        if not stream:
            try:
                async with self._budgeted_attempt(
                    final_payload,
                    route="converse",
                    stream=False,
                    call_id=call_id,
                    round_number=round_number,
                    attempt_number=1,
                    phase="final",
                ) as _h:
                    try:
                        result = await self._sdk_create(final_payload, handle=_h)
                    except Exception as dispatch_exc:
                        await _h.uncertain("final_dispatch_failed")
                        raise BudgetExhausted(
                            "final dispatch failed", report={"partial_text": partial_text}
                        ) from dispatch_exc
                    await _h.settle(result.get("usage"))
                    return result
            except BudgetExhausted as bx:
                bx.report = {**(bx.report or {}), "partial_text": partial_text}
                raise

        # Streaming: `_budgeted_attempt`'s `async with` cleanup (mark
        # uncertain if the handle is still unresolved) must NOT fire until
        # the CALLER (ask_stream) finishes consuming the returned stream and
        # settles via the handle at the metadata event — a `return` from
        # inside the `async with` would close it immediately, marking the
        # reservation uncertain before it was ever settled. Enter/exit the
        # context manager manually instead, closing it only once the
        # wrapped generator is exhausted (spec §2.4).
        attempt_cm = self._budgeted_attempt(
            final_payload,
            route="converse",
            stream=True,
            call_id=call_id,
            round_number=round_number,
            attempt_number=1,
            phase="final",
        )
        try:
            _h = await attempt_cm.__aenter__()
        except BudgetExhausted as bx:
            bx.report = {**(bx.report or {}), "partial_text": partial_text}
            raise
        try:
            stream_iter = await self._sdk_stream(final_payload, handle=_h)
        except Exception as dispatch_exc:
            await _h.uncertain("final_dispatch_failed")
            await attempt_cm.__aexit__(type(dispatch_exc), dispatch_exc, dispatch_exc.__traceback__)
            raise BudgetExhausted("final dispatch failed", report={"partial_text": partial_text}) from dispatch_exc

        async def _wrapped_stream():
            try:
                async for event in stream_iter:
                    yield event
            finally:
                await attempt_cm.__aexit__(None, None, None)

        return _wrapped_stream(), _h

    @asynccontextmanager
    async def _budgeted_attempt(
        self,
        payload: Dict[str, Any],
        *,
        route: str,
        stream: bool,
        call_id: str,
        round_number: int,
        attempt_number: int,
        phase: str = "work",
    ):
        """Reserve → yield a resolution handle → guarantee exactly-once resolution (spec §2.2/§2.4).

        Args:
            payload: The prepared request body (Converse ``payload`` dict or
                the native ``invoke_model`` body), mutated in place to lower
                its output cap to the admitted reservation.
            route: ``"converse"`` or ``"invoke_model"`` — selects the cap
                slot and the usage-normalization shape.
            stream: Whether this attempt will be dispatched as a stream
                (informational only; settlement still happens via
                ``handle.settle``/``handle.uncertain``).
            call_id: Identifier shared by every physical attempt of one
                public-method invocation.
            round_number: The tool-use round this attempt belongs to.
            attempt_number: 1-based attempt counter within the round
                (incremented for a fallback-model retry).
            phase: ``"work"`` or ``"final"`` (spec §2.3).

        Yields:
            An :class:`_AttemptHandle` — a pass-through handle
            (``reservation=None``) when no budget scope is active.
        """
        scope = current_budget_scope()
        if scope is None:
            yield _AttemptHandle(client=self.client)
            return
        adapter = self._get_budget_adapter()
        estimate = await adapter.count_input(payload, route=route, mode=scope.policy.budget_mode, endpoint=self._region)
        thinking = (payload.get("additionalModelRequestFields") or {}).get("thinking") or {}
        min_output_tokens = int(thinking["budget_tokens"]) + 1 if thinking.get("budget_tokens") else 1
        current_cap, set_cap = self._budget_cap_slot(payload, route)
        max_output_tokens = current_cap or self._default_max_tokens
        reservation = await scope.ledger.reserve(
            estimate,
            max_output_tokens=max_output_tokens,
            min_output_tokens=min_output_tokens,
            call_id=call_id,
            round_number=round_number,
            attempt_number=attempt_number,
            phase=phase,
        )
        # Always forward an explicit bounded output parameter (spec §2.2).
        set_cap(reservation.output_cap)
        handle = _AttemptHandle(
            client=await self._get_budgeted_client(),
            reservation=reservation,
            ledger=scope.ledger,
            adapter=adapter,
            route=route,
        )
        try:
            yield handle
        finally:
            if not handle.done:
                await handle.uncertain("unresolved")

    async def close(self) -> None:
        """Close the shared client and every per-loop budgeted (no-retry) client (spec §2.4)."""
        budgeted = self.__dict__.get("_budgeted_clients_by_loop") or {}
        for client in list(budgeted.values()):
            try:
                await client.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                self.logger.debug("Bedrock: error closing a budgeted client", exc_info=True)
        budgeted.clear()
        await super().close()

    async def _sdk_create(self, payload: dict, handle: Optional[_AttemptHandle] = None) -> Dict[str, Any]:
        """Dispatch a non-streaming ``converse()`` call.

        ``handle`` given (budgeted attempt): unchanged. No handle and ``self.retry_policy`` set: the call
        runs inside ``self._retry_call`` on the per-loop no-retry client (``_get_budgeted_client``).
        No handle and no policy: unchanged (shared adaptive-retry client).
        """
        if handle is not None:
            return await handle.client.converse(**payload)
        if self.retry_policy is None:
            return await self.client.converse(**payload)
        client = await self._get_budgeted_client()
        return await self._retry_call(lambda: client.converse(**payload), retry_on=self._is_retryable_error)

    async def _sdk_stream(
        self, payload: dict, handle: Optional[_AttemptHandle] = None
    ) -> AsyncIterator[Dict[str, Any]]:
        """Dispatch a streaming ``converse_stream()`` call.

        Returns:
            The ``stream`` async iterator of Converse stream events
            (``contentBlockStart`` / ``contentBlockDelta`` /
            ``contentBlockStop`` / ``messageStop`` / ``metadata``).
        """
        client = handle.client if handle is not None else self.client
        response = await client.converse_stream(**payload)
        return response["stream"]

    # ------------------------------------------------------------------
    # Message / tool schema adaptation
    # ------------------------------------------------------------------

    def _format_history(self, history: Sequence[HistoryMessage]) -> List[Dict[str, Any]]:
        """Render conversation history in Bedrock Converse message shape.

        Overrides :meth:`AbstractClient._format_history` (which emits
        Anthropic-shaped ``{"type": "text", "text": ...}`` blocks) to emit
        Converse's ``{"text": ...}`` blocks, matching this client's
        :meth:`_prepare_messages` override so the whole message list is
        already Converse-shaped before :meth:`_to_bedrock_messages` runs.

        Args:
            history: Provider-neutral messages from
                :func:`parrot.memory.render_history`.

        Returns:
            Converse-shaped ``{"role", "content": [{"text": ...}]}`` dicts.
        """
        return [{"role": message.role, "content": [{"text": message.content}]} for message in history]

    def _prepare_messages(self, prompt: str, files: Optional[List[Union[str, Path]]] = None) -> List[Dict[str, Any]]:
        """Build the initial Bedrock Converse user message.

        Overrides :meth:`AbstractClient._prepare_messages` (which produces
        Anthropic-shaped ``{"type": "text", "text": ...}`` blocks) to emit
        Bedrock Converse's ``{"text": ...}`` block shape directly. Keeps the
        same ``(prompt, files)`` signature so it remains a drop-in override
        for :meth:`AbstractClient._build_messages`, which calls it internally
        to encode the current turn.

        Note:
            File/image attachments are not yet supported for Bedrock
            Converse in this client — a warning is logged and files are
            skipped (no Bedrock-specific encoding implemented yet).
        """
        if files:
            self.logger.warning(
                "BedrockConverseClient: file/image attachments are not yet " "supported (%d file(s) ignored).",
                len(files),
            )
        return [{"role": "user", "content": [{"text": prompt}]}]

    @staticmethod
    def _to_bedrock_content_block(block: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Convert a single ai-parrot (Anthropic-shaped) content block to
        Bedrock Converse shape.

        Returns:
            The converted block, the block unchanged if it is already
            Bedrock-shaped (e.g. re-appended assistant turns), or ``None``
            for block types Bedrock Converse does not support yet (e.g. raw
            file-path attachments) — callers must filter out ``None``.
        """
        block_type = block.get("type")
        if block_type == "text":
            return {"text": block.get("text", "")}
        if block_type == "tool_use":
            return {
                "toolUse": {
                    "toolUseId": block.get("id"),
                    "name": block.get("name"),
                    "input": block.get("input", {}),
                }
            }
        if block_type == "tool_result":
            result_block: Dict[str, Any] = {
                "toolUseId": block.get("tool_use_id"),
                "content": [{"text": str(block.get("content", ""))}],
            }
            if block.get("is_error"):
                result_block["status"] = "error"
            return {"toolResult": result_block}
        if block_type == "file":
            # Not yet supported — dropped (see _prepare_messages note).
            return None
        # Already Bedrock-shaped (e.g. text/toolUse/toolResult/reasoningContent
        # blocks re-appended verbatim from a previous converse() response).
        if any(key in block for key in ("text", "toolUse", "toolResult", "reasoningContent")):
            return block
        return None

    def _to_bedrock_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert a list of ai-parrot conversation messages into Bedrock
        Converse ``messages`` shape (``role`` + list of Converse content
        blocks).

        Args:
            messages: Messages as produced by
                :meth:`AbstractClient._build_messages` (already
                Bedrock-shaped here, since this client overrides both
                ``_format_history`` and ``_prepare_messages``, mixed with any
                blocks re-appended by the tool-use loop).

        Returns:
            Messages with content blocks in Bedrock Converse shape.
            Messages with no convertible content blocks are dropped.
        """
        converted: List[Dict[str, Any]] = []
        for message in messages:
            role = message.get("role")
            content = message.get("content")
            if isinstance(content, str):
                blocks = [{"text": content}]
            else:
                blocks = [
                    converted_block
                    for block in (content or [])
                    if (converted_block := self._to_bedrock_content_block(block)) is not None
                ]
            if blocks:
                converted.append({"role": role, "content": blocks})
        return converted

    def _sdk_accepts_cache_point(self) -> bool:
        """Whether the installed botocore knows the ``cachePoint`` system block.

        An older botocore rejects the block in its local parameter validation,
        before any request is sent. When the service model cannot be read the
        block is assumed to be accepted.

        Returns:
            ``False`` only when the loaded service model has a
            ``SystemContentBlock`` shape without a ``cachePoint`` member.
        """
        try:
            members = self.client.meta.service_model.shape_for("SystemContentBlock").members
        except Exception:  # noqa: BLE001 - no client yet, or an unexpected service model
            return True
        return "cachePoint" in members if isinstance(members, dict) else True

    @staticmethod
    def _as_segments(system_prompt: Any, *, cacheable: bool) -> list:
        """Normalize a system prompt to a list of ``CacheableSegment``.

        Args:
            system_prompt: A plain string or a list of
                :class:`~parrot.bots.prompts.segments.CacheableSegment`.
            cacheable: Cache eligibility given to a plain-string prompt.

        Returns:
            The segments; blank ones are dropped (Converse rejects an empty
            text block).
        """
        from ...bots.prompts.segments import CacheableSegment

        if isinstance(system_prompt, list):
            return [seg for seg in system_prompt if seg.text and seg.text.strip()]
        if not system_prompt:
            return []
        return [CacheableSegment(text=system_prompt, cacheable=cacheable)]

    @staticmethod
    def _append_system_text(system_prompt: Any, extra: str) -> Any:
        """Append *extra* to a system prompt that is a string or a segment list.

        Args:
            system_prompt: A plain string, a list of ``CacheableSegment``, or ``None``.
            extra: Text to add after the existing prompt.

        Returns:
            A string for a string/empty prompt; for a segment list, a new list
            ending with *extra* as a non-cacheable segment.
        """
        if isinstance(system_prompt, list):
            from ...bots.prompts.segments import CacheableSegment

            return [*system_prompt, CacheableSegment(text=extra, cacheable=False)]
        return f"{system_prompt}\n\n{extra}" if system_prompt else extra

    def _apply_cache_hints(
        self,
        payload: Dict[str, Any],
        segments: list,
        trace_context: Optional[TraceContext] = None,
    ) -> Dict[str, Any]:
        """Write the Converse ``system`` blocks, with ``cachePoint`` checkpoints.

        FEAT-181 — overrides the :class:`AbstractClient` no-op. Consecutive
        cacheable segments merge into one text block and a ``cachePoint`` block
        follows each cacheable block (the last :data:`MAX_CACHE_POINTS` of them).
        A checkpoint in ``system`` also covers ``toolConfig``, which precedes
        the system prompt in the cached prefix.

        No checkpoint is written when no segment is cacheable, when the model
        does not accept the block (:func:`supports_prompt_cache`) or when the
        installed botocore does not know it; the text blocks are still written.

        Args:
            payload: The Converse request payload; ``modelId`` must be set.
            segments: List of
                :class:`~parrot.bots.prompts.segments.CacheableSegment` objects.
            trace_context: Optional trace context for the cache lifecycle event.

        Returns:
            ``payload``, with ``system`` set when there is any segment text.
        """
        segments = self._as_segments(segments, cacheable=False)
        if not segments:
            return payload
        model = str(payload.get("modelId", ""))
        wanted = any(seg.cacheable for seg in segments)
        enabled = wanted and supports_prompt_cache(model) and self._sdk_accepts_cache_point()

        # Each group is (cacheable, texts); one group becomes one text block.
        groups: List[tuple] = []
        for seg in segments:
            if seg.cacheable and groups and groups[-1][0]:
                groups[-1][1].append(seg.text)
            else:
                groups.append((seg.cacheable, [seg.text]))
        cacheable_groups = sum(1 for cacheable, _ in groups if cacheable)
        unmarked = max(cacheable_groups - MAX_CACHE_POINTS, 0)

        blocks: List[Dict[str, Any]] = []
        marked = 0
        seen_cacheable = 0
        for cacheable, texts in groups:
            blocks.append({"text": "\n\n".join(texts)})
            if not (enabled and cacheable):
                continue
            seen_cacheable += 1
            if seen_cacheable > unmarked:
                blocks.append(copy.deepcopy(_CACHE_POINT_BLOCK))
                marked += 1
        payload["system"] = blocks

        if not wanted:
            return payload
        tc = trace_context if trace_context is not None else TraceContext.new_root()
        if not enabled:
            self.events.emit_nowait(
                PromptCacheSkippedEvent(
                    trace_context=tc,
                    client_name=self.client_name,
                    model=model,
                    reason="provider_unsupported",
                    source_type="client",
                    source_name="bedrock",
                )
            )
            return payload
        cacheable_segs = [seg for seg in segments if seg.cacheable]
        self.events.emit_nowait(
            PromptCacheAppliedEvent(
                trace_context=tc,
                client_name=self.client_name,
                model=model,
                blocks_marked=marked,
                est_tokens=sum(len(seg.text) // 4 for seg in cacheable_segs),
                segment_hashes=tuple(hashlib.sha256(seg.text.encode()).hexdigest() for seg in cacheable_segs),
                source_type="client",
                source_name="bedrock",
            )
        )
        return payload

    def _inference_config(
        self,
        model_id: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Build the Converse ``inferenceConfig`` block for *model_id*.

        ``temperature`` is omitted for the 2026-generation models that reject
        sampling parameters (see :func:`rejects_sampling_params`) — sending it
        fails the whole call with a ``ValidationException`` instead of being
        ignored.

        Args:
            model_id: The already-translated Bedrock model ID.
            max_tokens: Per-call output cap; falls back to ``self.max_tokens``
                then 4096.
            temperature: Per-call sampling temperature; falls back to
                ``self.temperature``.

        Returns:
            The ``inferenceConfig`` dict for the Converse payload.
        """
        config: Dict[str, Any] = {
            "maxTokens": self._resolve_max_tokens(max_tokens),
        }
        if not rejects_sampling_params(model_id):
            config["temperature"] = temperature if temperature is not None else self.temperature
        return config

    def _prepare_tools(self, filter_names: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Convert registered tools to Bedrock Converse ``toolSpec`` format.

        Overrides :meth:`AbstractClient._prepare_tools`, which only
        recognises a fixed set of ``client_type`` values (openai / google /
        groq / vertex, else Anthropic) and does not know about
        ``bedrock-converse``. Uses
        :class:`~parrot.tools.manager.ToolSchemaAdapter` with
        :attr:`~parrot.tools.manager.ToolFormat.BEDROCK` (TASK-1743)
        instead.

        Args:
            filter_names: If given, only tools whose name is in this list
                are included (used by lazy-loading tool search).

        Returns:
            A list of ``{"toolSpec": {...}}`` envelopes suitable for
            ``toolConfig.tools`` in a Converse API request.
        """
        manager_tools = self._visible_tool_schemas(ToolFormat.BEDROCK)

        tool_specs: List[Dict[str, Any]] = []
        processed: set = set()
        request_names = set(self._current_request_tools())
        for schema in manager_tools:
            clean_schema = schema.copy()
            clean_schema.pop("_tool_instance", None)
            tool_name = clean_schema.get("toolSpec", {}).get("name")

            if filter_names is not None and tool_name not in filter_names and tool_name not in request_names:
                continue
            if tool_name and tool_name not in processed:
                tool_specs.append(clean_schema)
                processed.add(tool_name)

        self.logger.debug("Prepared %d Bedrock tool specs", len(tool_specs))
        return tool_specs

    def _parse_json_schema_output(self, text: str) -> Any:
        """Parse a raw-JSON-Schema structured-output response (Module 5).

        Used for the ``output_schema`` param (a plain JSON Schema dict, as
        opposed to ``structured_output``/``output_type`` which target a
        Pydantic/dataclass type via
        :class:`~parrot.models.outputs.StructuredOutputConfig`). Falls back
        to markdown-code-block extraction, then to the raw text, if direct
        JSON parsing fails.

        Args:
            text: The assistant's response text, expected to contain a JSON
                document per the schema instruction injected into the
                system prompt.

        Returns:
            The parsed JSON value (usually a ``dict``), or the original
            text unchanged if it could not be parsed as JSON.
        """
        try:
            return self._json.loads(text)
        except Exception:
            pass
        try:
            candidate = self._extract_json_from_response(text)
            return self._json.loads(candidate)
        except Exception:
            return text

    # ------------------------------------------------------------------
    # Guardrails (Module 5)
    # ------------------------------------------------------------------

    async def apply_guardrail_text(self, text: str, source: str = "OUTPUT") -> str:
        """Apply the configured Bedrock guardrail to standalone text.

        Calls Bedrock's ``apply_guardrail()`` API directly (not via
        ``converse()``) — useful for filtering text that did not originate
        from a Converse call (e.g. transcriptions, as used by
        :class:`~parrot.clients.amazon.nova.audio.NovaAudio` via
        :meth:`~parrot.clients.amazon.nova.audio.NovaAudio._apply_pii_guardrail`,
        TASK-1748/FEAT-315).

        Args:
            text: The text to filter.
            source: Guardrail content source — ``"INPUT"`` or ``"OUTPUT"``
                (default).

        Returns:
            The guardrail-processed text, or the original *text* unchanged
            if no guardrail is configured on this client (``guardrail_id``/
            ``guardrail_version`` were not passed to ``__init__``).
        """
        if not self._guardrail_id or not self._guardrail_version:
            return text

        await self._ensure_client()
        response = await self.client.apply_guardrail(
            guardrailIdentifier=self._guardrail_id,
            guardrailVersion=self._guardrail_version,
            source=source,
            content=[{"text": {"text": text}}],
        )
        output_blocks = response.get("outputs", [])
        processed_text = "".join(block.get("text", "") for block in output_blocks if "text" in block)
        return processed_text or text

    # ------------------------------------------------------------------
    # invoke_model fallback for non-ARN-versioned model IDs (Module 5)
    # ------------------------------------------------------------------

    async def _invoke_native(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: float = 0.0,
        system_prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fallback to ``invoke_model()`` for models without ARN-versioned IDs.

        Some Bedrock-hosted models (e.g. Opus 4.8, Fable 5) are not yet
        available via the Converse envelope and must be called through
        ``invoke_model()`` using the Anthropic-native request/response
        payload format directly (``anthropic_version`` +
        ``messages``/``content`` blocks with ``"type"`` keys — the same
        shape :class:`~parrot.clients.anthropic.AnthropicClient` sends).

        Args:
            messages: Anthropic-native messages (``{"role", "content":
                [{"type": "text", "text": ...}]}``).
            model: Bedrock model ID (already translated). Falls back to
                ``self.model`` translated via :meth:`_translate_model`.
            max_tokens: Maximum completion tokens. ``None`` (the default)
                resolves via :meth:`_resolve_max_tokens` — the per-instance
                ``max_tokens``, then :attr:`_default_max_tokens` (4096).
            temperature: Sampling temperature.
            system_prompt: Optional system prompt string.

        Returns:
            The decoded Anthropic-native response body (``dict``) — NOT the
            Converse envelope shape.
        """
        max_tokens = self._resolve_max_tokens(max_tokens)
        await self._ensure_client()
        resolved_model = model or self._translate_model(self.model)
        max_tokens = self._resolve_max_tokens(max_tokens, resolved_model, for_invoke=True)

        body: Dict[str, Any] = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": max_tokens,
            "messages": messages,
        }
        # Same rejection as the Converse path — the 2026-generation models
        # answer a request carrying ``temperature`` with a 400.
        if not rejects_sampling_params(resolved_model):
            body["temperature"] = temperature
        if system_prompt:
            body["system"] = system_prompt

        async with self._budgeted_attempt(
            body,
            route="invoke_model",
            stream=False,
            call_id=str(uuid.uuid4()),
            round_number=1,
            attempt_number=1,
        ) as _hn:
            try:
                response = await _hn.client.invoke_model(
                    modelId=resolved_model,
                    body=json.dumps(body),
                    contentType="application/json",
                    accept="application/json",
                )
            except Exception:
                await _hn.uncertain("dispatch_failed")
                raise
            response_body = await response["body"].read()
            decoded = json.loads(response_body)
            await _hn.settle(decoded.get("usage"))
            return decoded

    # ------------------------------------------------------------------
    # Public API: ask / ask_stream / resume / invoke
    # ------------------------------------------------------------------

    @request_scoped_tools
    async def ask(
        self,
        prompt: str,
        model: Optional[str] = None,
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
        thinking_budget: Optional[int] = None,
        output_schema: Optional[Dict[str, Any]] = None,
        prompt_cache: bool = False,
        guardrail_id: Optional[str] = None,
        guardrail_version: Optional[str] = None,
        max_iterations: Optional[int] = None,
    ) -> AIMessage:
        """Ask Bedrock a question via the Converse API, with tool-use loop.

        Args:
            deep_research: Not yet supported for Bedrock — logged and
                ignored.
            background: Not yet supported for Bedrock — logged and ignored.
            lazy_loading: Not yet supported for Bedrock — falls back to
                eager tool preparation.
            thinking_budget: When set, enables extended thinking via
                ``additionalModelRequestFields.thinking`` (Module 5). Only
                supported by specific models (Claude Sonnet 4 family, etc.);
                the resulting ``reasoningContent`` blocks (text + opaque
                ``signature``) are preserved verbatim across tool-use
                rounds and are available on the returned ``AIMessage`` via
                ``raw_response`` (no dedicated field — see spec §6).
                FEAT-482 Module 3: on 2026-generation Anthropic models
                that reject ``budget_tokens`` (Opus 5, Fable 5, Opus
                4.8/4.7, Sonnet 5, Mythos 5 — see
                :func:`_requires_adaptive_thinking`), the value is used
                only as an on/off switch and the request instead carries
                ``{"type": "adaptive"}``. Amazon Nova and older Anthropic
                models keep the ``budget_tokens`` shape byte-identically.
            output_schema: Optional raw JSON Schema dict. When provided, a
                schema-in-system-prompt instruction is injected (Module 5)
                and the final response text is parsed as JSON into
                ``AIMessage.structured_output`` (``is_structured=True``).
                Distinct from ``structured_output`` (which targets a
                Pydantic/dataclass type via
                :class:`~parrot.models.outputs.StructuredOutputConfig`) —
                use this when you only have a raw JSON Schema, not a type.
            prompt_cache: When ``True``, marks a plain-string system prompt
                as a cache point (Module 5) via ``system=[{"text": ...},
                {"cachePoint": {"type": "default"}}]``. A segmented system
                prompt (``List[CacheableSegment]``, sent by a bot with
                ``prompt_caching`` on) is cached by its own flags, whatever
                this argument says — see :meth:`_apply_cache_hints`, which
                also lists when the checkpoint is left out. Cache hit/miss
                metrics arrive via ``cacheReadInputTokens`` /
                ``cacheWriteInputTokens`` in ``CompletionUsage.extra_usage``
                (already surfaced by ``CompletionUsage.from_bedrock()``,
                TASK-1742). For multi-round tool-use calls, these two
                counters are the **sum across all rounds** (FEAT-404, U1) —
                not the last round's values — because
                ``CompletionUsage.__add__`` shallow-merges ``extra_usage``
                right-hand-wins and would otherwise silently drop earlier
                rounds' cache accounting.
            guardrail_id: Per-call guardrail identifier override. Falls back
                to the identifier passed to ``__init__``.
            guardrail_version: Per-call guardrail version override. Falls
                back to the version passed to ``__init__``.
            max_iterations: Per-call tool-round limit (FEAT-1015 §2). ``None``
                uses the client default (15). After that many executed tool
                rounds, a response still requesting tools is discarded and one
                tools-disabled synthesis turn produces the answer, marked via
                ``metadata["max_iterations_reached"]``.
        """
        # FEAT-1015 §7: resolve the round limit before any lifecycle event or
        # request so an invalid value fails fast.
        _max_tool_rounds = self._resolve_max_iterations(max_iterations)
        await self._ensure_client()

        _use_tools = use_tools if use_tools is not None else self.enable_tools
        resolved_model = self._translate_model(model)
        turn_id = str(uuid.uuid4())
        original_prompt = prompt

        if deep_research or background:
            self.logger.warning(
                "BedrockConverseClient.ask(): deep_research/background are " "not yet supported; ignoring."
            )
        if lazy_loading:
            self.logger.warning(
                "BedrockConverseClient.ask(): lazy_loading is not yet "
                "supported; falling back to eager tool preparation."
            )

        resolved_system_prompt = system_prompt
        messages = self._build_messages(prompt, files, history)
        bedrock_messages = self._to_bedrock_messages(messages)

        _lc_tc = self._emit_before_call(
            client_name=self.client_name,
            model=resolved_model,
            temperature=temperature if temperature is not None else self.temperature,
            system_prompt=self._resolve_system_prompt(resolved_system_prompt),
            has_tools=bool(_use_tools),
            parent_trace=None,
        )
        _lc_t0 = time.perf_counter()

        output_config = self._get_structured_config(structured_output)
        if output_config:
            schema_instruction = output_config.format_schema_instruction()
            resolved_system_prompt = self._append_system_text(resolved_system_prompt, schema_instruction)
        elif output_schema:
            # Module 5: schema-in-system-prompt structured output from a raw
            # JSON Schema dict (no Pydantic/dataclass type available).
            schema_instruction = "Respond with valid JSON matching this schema: " f"{json.dumps(output_schema)}"
            resolved_system_prompt = self._append_system_text(resolved_system_prompt, schema_instruction)

        payload: Dict[str, Any] = {
            "modelId": resolved_model,
            "messages": bedrock_messages,
            "inferenceConfig": self._inference_config(resolved_model, max_tokens, temperature),
        }
        if resolved_system_prompt:
            payload = self._apply_cache_hints(
                payload,
                self._as_segments(resolved_system_prompt, cacheable=prompt_cache),
                trace_context=_lc_tc,
            )

        additional_fields: Dict[str, Any] = {}
        if thinking_budget:
            if _requires_adaptive_thinking(resolved_model):
                # FEAT-482 Module 3: modern Anthropic models (Opus 5, Fable
                # 5, Opus 4.8/4.7, Sonnet 5) 400 on the legacy
                # ``budget_tokens`` shape and require ``{"type":
                # "adaptive"}`` instead. Effort is deliberately left at
                # Bedrock's own default rather than threading a new
                # ``effort`` parameter through this call — the caller's
                # ``thinking_budget`` value has no adaptive-shape
                # equivalent to carry.
                additional_fields["thinking"] = {"type": "adaptive"}
            else:
                additional_fields["thinking"] = {
                    "type": "enabled",
                    "budget_tokens": thinking_budget,
                }
        if additional_fields:
            payload["additionalModelRequestFields"] = additional_fields

        resolved_guardrail_id = guardrail_id or self._guardrail_id
        resolved_guardrail_version = guardrail_version or self._guardrail_version
        if resolved_guardrail_id and resolved_guardrail_version:
            payload["guardrailConfig"] = {
                "guardrailIdentifier": resolved_guardrail_id,
                "guardrailVersion": resolved_guardrail_version,
            }

        if _use_tools:
            tool_specs = self._prepare_tools()
            if tool_specs:
                payload["toolConfig"] = {"tools": tool_specs}

        all_tool_calls: List[ToolCall] = []
        used_fallback = False
        result: Dict[str, Any] = {}
        content_blocks: List[Dict[str, Any]] = []

        # FEAT-404: per-round token usage accumulation across the tool loop
        # (mirrors the FEAT-397 idiom in AnthropicClient.ask()).
        _lc_round_number = 0
        _lc_accumulated_usage: Optional[CompletionUsage] = None
        # FEAT-550: one call_id per public-method invocation; every physical
        # SDK attempt (including a fallback-model retry) reserves anew.
        _budget_call_id = str(uuid.uuid4())
        # FEAT-550 §2.3: True once a final tools-disabled attempt forced the
        # answer (owner's ordinary work was denied by the ledger).
        _budget_forced = False
        # FEAT-1015 §2: executed tool rounds so far, and True once the
        # tools-disabled round-limit synthesis turn has been dispatched.
        _executed_tool_rounds = 0
        _synthesis_dispatched = False

        while True:
            # FEAT-404: time this round's SDK call (including a fallback
            # retry, if any) for the round event's duration_ms.
            _lc_round_t0 = time.perf_counter()
            _budget_round_number = _lc_round_number + 1
            _budget_exhausted: Optional[BudgetExhausted] = None
            try:
                async with self._budgeted_attempt(
                    payload,
                    route="converse",
                    stream=False,
                    call_id=_budget_call_id,
                    round_number=_budget_round_number,
                    attempt_number=1,
                ) as _h:
                    try:
                        result = await self._sdk_create(payload, handle=_h)
                    except Exception:
                        await _h.uncertain("dispatch_failed")
                        raise
                    await _h.settle(result.get("usage"))
            except BudgetExhausted as bx:
                _budget_exhausted = bx
            except Exception as e:
                if self._should_use_fallback(payload["modelId"], e):
                    self.logger.warning(
                        "Bedrock model %s capacity error: %s. Retrying with fallback: %s",
                        payload["modelId"],
                        e,
                        self._fallback_model,
                    )
                    payload["modelId"] = self._translate_model(self._fallback_model)
                    used_fallback = True
                    try:
                        async with self._budgeted_attempt(
                            payload,
                            route="converse",
                            stream=False,
                            call_id=_budget_call_id,
                            round_number=_budget_round_number,
                            attempt_number=2,
                        ) as _h2:
                            try:
                                result = await self._sdk_create(payload, handle=_h2)
                            except Exception:
                                await _h2.uncertain("dispatch_failed")
                                raise
                            await _h2.settle(result.get("usage"))
                    except BudgetExhausted as bx2:
                        _budget_exhausted = bx2
                    except Exception as fallback_exc:
                        # FEAT-548 Finding #1: emit ClientCallFailedEvent
                        await self._emit_failed_call_safe(
                            _lc_tc,
                            client_name=self.client_name,
                            model=resolved_model,
                            t0=_lc_t0,
                            exc=fallback_exc,
                        )
                        raise
                else:
                    # FEAT-548 Finding #1: emit ClientCallFailedEvent
                    await self._emit_failed_call_safe(
                        _lc_tc,
                        client_name=self.client_name,
                        model=resolved_model,
                        t0=_lc_t0,
                        exc=e,
                    )
                    raise

            if _budget_exhausted is not None:
                # Ordinary work is denied: the owner attempts ONE tools-disabled
                # final attempt; a child scope re-raises to its owner (spec §2.3).
                result = await self._finalize_budgeted(
                    payload,
                    bedrock_messages=bedrock_messages,
                    content_blocks=content_blocks,
                    all_tool_calls=all_tool_calls,
                    call_id=_budget_call_id,
                    round_number=_budget_round_number,
                    resolved_model=resolved_model,
                    partial_text=self._partial_text_from_messages(bedrock_messages),
                )
                _budget_forced = True
                content_blocks = result.get("output", {}).get("message", {}).get("content", [])
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                _bq_scope = current_budget_scope()
                if _bq_scope is not None and (
                    result.get("stopReason") in ("tool_use", "max_tokens")
                    or any(isinstance(b, dict) and "toolUse" in b for b in content_blocks)
                ):
                    await _bq_scope.ledger.set_answer_complete(False)
                break

            _lc_round_number += 1
            _lc_round_duration_ms = (time.perf_counter() - _lc_round_t0) * 1000

            # FEAT-404: build this round's usage and accumulate. Rounds
            # where the provider reported no usage are skipped (accumulator
            # untouched); the round event still fires with usage=None.
            _lc_round_raw_usage = result.get("usage") or None
            if _lc_round_raw_usage:
                _lc_round_usage = CompletionUsage.from_bedrock(_lc_round_raw_usage)
                if _lc_accumulated_usage is None:
                    _lc_accumulated_usage = _lc_round_usage
                else:
                    # __add__ shallow-merges extra_usage right-hand-wins, so
                    # capture the pre-add cache counters before they are
                    # overwritten by this round's values (spec §2, U1).
                    _lc_prev_cache_read = _lc_accumulated_usage.extra_usage.get("cacheReadInputTokens", 0) or 0
                    _lc_prev_cache_write = _lc_accumulated_usage.extra_usage.get("cacheWriteInputTokens", 0) or 0
                    _lc_accumulated_usage = _lc_accumulated_usage + _lc_round_usage
                    # Re-sum the two cache counters explicitly so multi-round
                    # totals honour the ask() docstring (spec §2, U1) instead
                    # of reporting only the last round's cache accounting.
                    _lc_accumulated_usage.extra_usage["cacheReadInputTokens"] = _lc_prev_cache_read + (
                        _lc_round_usage.extra_usage.get("cacheReadInputTokens", 0) or 0
                    )
                    _lc_accumulated_usage.extra_usage["cacheWriteInputTokens"] = _lc_prev_cache_write + (
                        _lc_round_usage.extra_usage.get("cacheWriteInputTokens", 0) or 0
                    )
            else:
                _lc_round_usage = None

            message = result.get("output", {}).get("message", {})
            content_blocks = message.get("content", [])

            if _synthesis_dispatched:
                # FEAT-1015 §2: the synthesis turn ends the loop whatever the
                # stop reason; its tool calls are never executed. An active
                # budget ledger is marked incomplete when tools remain.
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                _bq_scope = current_budget_scope()
                if _bq_scope is not None and (
                    result.get("stopReason") == "tool_use"
                    or any(isinstance(b, dict) and "toolUse" in b for b in content_blocks)
                ):
                    await _bq_scope.ledger.set_answer_complete(False)
                break

            if result.get("stopReason") == "tool_use":
                if _executed_tool_rounds >= _max_tool_rounds:
                    # FEAT-1015 §2: the limit of tool rounds has been executed
                    # and the model still asks for tools — discard this
                    # response (its usage above is already accumulated) and
                    # continue with one tools-disabled synthesis turn through
                    # the existing loop dispatch.
                    self.logger.warning(
                        "Bedrock ask(): max_iterations=%d reached; sending one tools-disabled synthesis turn.",
                        _max_tool_rounds,
                    )
                    payload = self._round_limit_payload(payload, all_tool_calls=all_tool_calls)
                    _synthesis_dispatched = True
                    continue
                tool_result_blocks = []
                _lc_round_tool_names: List[str] = []

                for block in content_blocks:
                    if "toolUse" not in block:
                        continue
                    tool_use = block["toolUse"]
                    tool_name = tool_use.get("name")
                    tool_input = tool_use.get("input", {})
                    tool_id = tool_use.get("toolUseId")

                    tc = ToolCall(id=tool_id, name=tool_name, arguments=tool_input)

                    try:
                        start_time = time.time()
                        tool_result = await self._execute_tool(tool_name, tool_input)
                        tc.result = tool_result
                        tc.execution_time = time.time() - start_time
                        tool_result_blocks.append(
                            {
                                "toolResult": {
                                    "toolUseId": tool_id,
                                    "content": [{"text": str(tool_result)}],
                                }
                            }
                        )
                    except Exception as e:
                        from parrot.core.exceptions import HumanInteractionInterrupt

                        from parrot.human.journal import HitlAuditUnavailable

                        if isinstance(e, HitlAuditUnavailable):
                            raise

                        if isinstance(e, HumanInteractionInterrupt):
                            e.session_id = current_session_id.get()
                            e.messages = bedrock_messages + [{"role": "assistant", "content": content_blocks}]
                            e.tool_call_id = tool_id
                            e.agent_name = resolved_model
                            # FEAT-550 §2.6: merge the namespaced budget envelope
                            # into the interrupt's state so a resume() can reattach.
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
                        tool_result_blocks.append(
                            {
                                "toolResult": {
                                    "toolUseId": tool_id,
                                    "content": [{"text": str(e)}],
                                    "status": "error",
                                }
                            }
                        )

                    all_tool_calls.append(tc)
                    _lc_round_tool_names.append(tool_name)

                _executed_tool_rounds += 1

                # FEAT-404: emit ClientRoundEvent after tool execution for
                # this round (mirrors AnthropicClient.ask(), claude.py:640-650).
                self._emit_round_event(
                    _lc_tc,
                    client_name=self.client_name,
                    model=resolved_model,
                    round_number=_lc_round_number,
                    usage=_lc_round_usage,
                    raw_usage=_lc_round_raw_usage,
                    tool_calls=_lc_round_tool_names,
                    duration_ms=_lc_round_duration_ms,
                )

                # Preserve the assistant turn verbatim (reasoningContent
                # blocks, with their signature, travel through unmodified —
                # see spec §7 "ReasoningContent signature corruption").
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                bedrock_messages.append({"role": "user", "content": tool_result_blocks})
                payload["messages"] = bedrock_messages
            else:
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                break

        final_output = None
        assistant_response_text = "".join(block.get("text", "") for block in content_blocks if "text" in block)
        if output_config and not _budget_forced:
            try:
                # Known-truncated output must not reach a custom parser either.
                self._raise_if_truncated(result.get("stopReason"), model=resolved_model)
                if output_config.custom_parser:
                    final_output = await output_config.custom_parser(assistant_response_text)
                else:
                    final_output = await self._parse_structured_output(
                        assistant_response_text,
                        output_config,
                        finish_reason=result.get("stopReason"),
                        model=resolved_model,
                    )
            except InvokeError:
                raise
            except Exception:
                final_output = assistant_response_text
        elif output_schema and not _budget_forced:
            final_output = self._parse_json_schema_output(assistant_response_text)
        elif _budget_forced and (output_config or output_schema):
            # FEAT-550 §2.3: a budget-forced final never reaches a custom
            # parser as if it were validated — raw text, marked incomplete.
            final_output = assistant_response_text
            _bq_scope = current_budget_scope()
            if _bq_scope is not None:
                await _bq_scope.ledger.set_answer_complete(False)

        # FEAT-524: no memory write — AbstractBot.save_conversation_turn is
        # the single writer.

        ai_message = AIMessageFactory.from_bedrock(
            response=result,
            input_text=original_prompt,
            model=payload["modelId"] if used_fallback else resolved_model,
            user_id=current_user_id.get(),
            session_id=current_session_id.get(),
            turn_id=turn_id,
            structured_output=final_output,
            tool_calls=all_tool_calls,
        )

        if used_fallback:
            ai_message.metadata["used_fallback_model"] = True
            ai_message.metadata["original_model"] = resolved_model
            ai_message.metadata["fallback_model"] = self._fallback_model

        # FEAT-1015 §2 (G4): the marker belongs only to an answer produced by
        # the round-limit synthesis response; budget-forced termination takes
        # precedence and never carries it.
        if _synthesis_dispatched and not _budget_forced:
            ai_message.metadata["max_iterations_reached"] = True

        # FEAT-404: replace the last-round-only usage with the accumulated
        # multi-round total. For single-round calls (no tool use), the
        # accumulated total equals the last (only) round's usage, so this
        # is a strict no-op for existing single-round behavior.
        if _lc_accumulated_usage is not None:
            if _lc_round_number > 1:
                _lc_accumulated_usage.extra_usage["rounds"] = _lc_round_number
            ai_message.usage = _lc_accumulated_usage

        # FEAT-550 §2.3: every budgeted answer carries the ledger's report;
        # forced termination surfaces stop_reason="budget_exhausted" while
        # keeping the provider's own value available via finish_reason below.
        _bq_scope = current_budget_scope()
        if _bq_scope is not None:
            if _budget_forced:
                ai_message.stop_reason = "budget_exhausted"
            ai_message.metadata["token_budget"] = (await _bq_scope.ledger.report()).model_dump()

        _lc_usage = ai_message.usage
        _lc_duration_ms = (time.perf_counter() - _lc_t0) * 1000
        if ai_message.response_time is None:
            ai_message.response_time = _lc_duration_ms / 1000
        await self._emit_after_call(
            _lc_tc,
            client_name=self.client_name,
            model=resolved_model,
            duration_ms=_lc_duration_ms,
            input_tokens=getattr(_lc_usage, "input_tokens", None) if _lc_usage else None,
            output_tokens=getattr(_lc_usage, "output_tokens", None) if _lc_usage else None,
            finish_reason=ai_message.stop_reason,
            usage=_lc_usage,
        )
        return ai_message

    @request_scoped_tools
    async def ask_stream(
        self,
        prompt: str,
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        system_prompt: Optional[str] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: bool = True,
        deep_research: bool = False,
        agent_config: Optional[Dict[str, Any]] = None,
        lazy_loading: bool = False,
        thinking_budget: Optional[int] = None,
        guardrail_id: Optional[str] = None,
        guardrail_version: Optional[str] = None,
        prompt_cache: bool = False,
        **kwargs,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream a Bedrock Converse response with tool-use support.

        Yields successive ``str`` chunks (mapped from ``contentBlockDelta``
        events), then a single final :class:`AIMessage` sentinel — the same
        streaming convention followed by every other client
        (:meth:`AnthropicClient.ask_stream`, etc.).

        When the model requests a tool during streaming, the tool is executed
        between streaming rounds: text from the current round is yielded as
        it arrives, then the tool executes (a brief pause the caller sees as
        a gap between chunks), and a new streaming round begins with the
        tool result injected into the conversation. This mirrors the
        ``while True`` tool loop in :meth:`ask` and the existing streaming
        tool support in the Google client.

        Args:
            use_tools: Whether to include tool definitions and run the
                streaming tool-call loop.  Defaults to ``True``.
            thinking_budget: See :meth:`ask` — enables extended thinking via
                ``additionalModelRequestFields.thinking`` (Module 5),
                including the FEAT-482 Module 3 adaptive-shape selection
                for 2026-generation Anthropic models.
            guardrail_id: Per-call guardrail identifier override. Falls back
                to the identifier passed to ``__init__``.
            guardrail_version: Per-call guardrail version override. Falls
                back to the version passed to ``__init__``.
            prompt_cache: See :meth:`ask` — caches a plain-string system
                prompt; a segmented one is cached by its own flags.
        """
        await self._ensure_client()

        resolved_model = self._translate_model(model)
        turn_id = str(uuid.uuid4())
        original_prompt = prompt

        if deep_research:
            self.logger.warning("BedrockConverseClient.ask_stream(): deep_research is not " "yet supported; ignoring.")
        if lazy_loading:
            self.logger.warning(
                "BedrockConverseClient.ask_stream(): lazy_loading is not "
                "yet supported; falling back to eager tool preparation."
            )

        resolved_system_prompt = system_prompt
        messages = self._build_messages(prompt, files, history)
        bedrock_messages = self._to_bedrock_messages(messages)

        payload: Dict[str, Any] = {
            "modelId": resolved_model,
            "messages": bedrock_messages,
            "inferenceConfig": self._inference_config(resolved_model, max_tokens, temperature),
        }
        if resolved_system_prompt:
            payload = self._apply_cache_hints(
                payload,
                self._as_segments(resolved_system_prompt, cacheable=prompt_cache),
            )

        if thinking_budget:
            if _requires_adaptive_thinking(resolved_model):
                # FEAT-482 Module 3: see the identical branch in ask().
                payload["additionalModelRequestFields"] = {"thinking": {"type": "adaptive"}}
            else:
                payload["additionalModelRequestFields"] = {
                    "thinking": {"type": "enabled", "budget_tokens": thinking_budget}
                }

        resolved_guardrail_id = guardrail_id or self._guardrail_id
        resolved_guardrail_version = guardrail_version or self._guardrail_version
        if resolved_guardrail_id and resolved_guardrail_version:
            payload["guardrailConfig"] = {
                "guardrailIdentifier": resolved_guardrail_id,
                "guardrailVersion": resolved_guardrail_version,
            }


        if use_tools and self.enable_tools:
            tool_specs = self._prepare_tools()
            if tool_specs:
                payload["toolConfig"] = {"tools": tool_specs}

        # FEAT-548: lifecycle instrumentation for ask_stream() — previously
        # missing entirely. Mirrors ask()'s _emit_before_call / _emit_after_call.
        _lc_tc_s = self._emit_before_call(
            client_name=self.client_name,
            model=resolved_model,
            temperature=temperature if temperature is not None else self.temperature,
            system_prompt=self._resolve_system_prompt(system_prompt),
            has_tools=bool(use_tools and self.enable_tools),
            parent_trace=None,
        )
        _lc_t0_s = time.perf_counter()

        # ── Streaming tool-call loop ──────────────────────────────────
        # Mirrors the while-True loop in ask() (line ~870). Each round
        # streams text chunks to the caller; when the model stops with
        # stopReason="tool_use", tools are executed between rounds and
        # the conversation continues.
        all_tool_calls: List[ToolCall] = []
        accumulated_text = ""
        stop_reason: Optional[str] = None
        usage_dict: Dict[str, Any] = {}
        _max_tool_rounds = 25  # safety cap, same depth as ask()
        # FEAT-550: one call_id per ask_stream() invocation; each round is a
        # fresh physical attempt admitted before dispatch (spec §2.2/§2.4).
        _budget_call_id_s = str(uuid.uuid4())
        _budget_forced = False

        for _round in range(_max_tool_rounds):
            # ── Stream one round ──────────────────────────────────────
            round_text = ""
            round_content_blocks: List[Dict[str, Any]] = []
            # Collect tool-use blocks from stream events.
            _current_tool_block: Optional[Dict[str, str]] = None
            _tool_use_blocks: List[Dict[str, Any]] = []

            try:
                async with self._budgeted_attempt(
                    payload,
                    route="converse",
                    stream=True,
                    call_id=_budget_call_id_s,
                    round_number=_round + 1,
                    attempt_number=1,
                ) as _hs:
                    try:
                        stream = await self._sdk_stream(payload, handle=_hs)
                    except Exception as _lc_stream_exc:
                        await _hs.uncertain("dispatch_failed")
                        # FEAT-548 Finding #1: emit ClientCallFailedEvent
                        await self._emit_failed_call_safe(
                            _lc_tc_s,
                            client_name=self.client_name,
                            model=resolved_model,
                            t0=_lc_t0_s,
                            exc=_lc_stream_exc,
                        )
                        raise
                    async for event in stream:
                        # --- Text chunks: yield immediately ---
                        delta = event.get("contentBlockDelta", {}).get("delta", {})
                        text_chunk = delta.get("text")
                        if text_chunk:
                            round_text += text_chunk
                            accumulated_text += text_chunk
                            yield text_chunk

                        # --- Tool-use block collection ---
                        if "contentBlockStart" in event:
                            start_body = event["contentBlockStart"].get("start", {})
                            if "toolUse" in start_body:
                                _current_tool_block = {
                                    "toolUseId": start_body["toolUse"].get("toolUseId", ""),
                                    "name": start_body["toolUse"].get("name", ""),
                                    "input_json": "",
                                }
                        # Accumulate streamed tool-input JSON fragments.
                        tool_use_delta = delta.get("toolUse")
                        if tool_use_delta and _current_tool_block is not None:
                            _current_tool_block["input_json"] += tool_use_delta.get("input", "")
                        if "contentBlockStop" in event and _current_tool_block is not None:
                            _tool_use_blocks.append(_current_tool_block)
                            _current_tool_block = None

                        if "messageStop" in event:
                            stop_reason = event["messageStop"].get("stopReason")
                        if "metadata" in event:
                            usage_dict = event["metadata"].get("usage", {})
                            await _hs.settle(usage_dict)
            except asyncio.CancelledError:
                # spec §2.3 table row 4: cancellation never starts finalization.
                raise
            except BudgetExhausted:
                # Ordinary work denied: the owner attempts ONE tools-disabled
                # final attempt, streaming its text in-band (spec §2.3/§2.4).
                final_stream, _hf = await self._finalize_budgeted(
                    payload,
                    bedrock_messages=bedrock_messages,
                    content_blocks=round_content_blocks,
                    all_tool_calls=all_tool_calls,
                    call_id=_budget_call_id_s,
                    round_number=_round + 1,
                    resolved_model=resolved_model,
                    partial_text=accumulated_text,
                    stream=True,
                )
                async for event in final_stream:
                    delta = event.get("contentBlockDelta", {}).get("delta", {})
                    text_chunk = delta.get("text")
                    if text_chunk:
                        round_text += text_chunk
                        accumulated_text += text_chunk
                        yield text_chunk
                    if "messageStop" in event:
                        stop_reason = event["messageStop"].get("stopReason")
                    if "metadata" in event:
                        usage_dict = event["metadata"].get("usage", {})
                        await _hf.settle(usage_dict)
                _budget_forced = True
                if round_text:
                    round_content_blocks.append({"text": round_text})
                bedrock_messages.append({"role": "assistant", "content": round_content_blocks})
                _bq_scope_s = current_budget_scope()
                if _bq_scope_s is not None and (stop_reason in ("tool_use", "max_tokens") or _tool_use_blocks):
                    await _bq_scope_s.ledger.set_answer_complete(False)
                break

            # ── Build the assistant content blocks for this round ─────
            if round_text:
                round_content_blocks.append({"text": round_text})
            for tb in _tool_use_blocks:
                try:
                    tool_input = json.loads(tb["input_json"]) if tb["input_json"] else {}
                except (json.JSONDecodeError, TypeError):
                    tool_input = {}
                round_content_blocks.append(
                    {
                        "toolUse": {
                            "toolUseId": tb["toolUseId"],
                            "name": tb["name"],
                            "input": tool_input,
                        }
                    }
                )

            bedrock_messages.append({"role": "assistant", "content": round_content_blocks})

            # ── Tool-use round: execute tools, loop ───────────────────
            if stop_reason == "tool_use" and _tool_use_blocks:
                tool_result_blocks: List[Dict[str, Any]] = []
                for tb in _tool_use_blocks:
                    try:
                        tool_input = json.loads(tb["input_json"]) if tb["input_json"] else {}
                    except (json.JSONDecodeError, TypeError):
                        tool_input = {}
                    tc = ToolCall(
                        id=tb["toolUseId"],
                        name=tb["name"],
                        arguments=tool_input,
                    )
                    try:
                        start_time = time.time()
                        tool_result = await self._execute_tool(tb["name"], tool_input)
                        tc.result = tool_result
                        tc.execution_time = time.time() - start_time
                        tool_result_blocks.append(
                            {
                                "toolResult": {
                                    "toolUseId": tb["toolUseId"],
                                    "content": [{"text": str(tool_result)}],
                                }
                            }
                        )
                    except Exception as e:
                        from parrot.core.exceptions import HumanInteractionInterrupt

                        from parrot.human.journal import HitlAuditUnavailable

                        if isinstance(e, HitlAuditUnavailable):
                            raise

                        if isinstance(e, HumanInteractionInterrupt):
                            e.session_id = current_session_id.get()
                            e.messages = bedrock_messages
                            e.tool_call_id = tb["toolUseId"]
                            e.agent_name = resolved_model
                            # FEAT-550 §2.6: merge the namespaced budget envelope
                            # into the interrupt's state so a resume() can reattach.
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
                        tool_result_blocks.append(
                            {
                                "toolResult": {
                                    "toolUseId": tb["toolUseId"],
                                    "content": [{"text": str(e)}],
                                    "status": "error",
                                }
                            }
                        )
                    all_tool_calls.append(tc)

                bedrock_messages.append({"role": "user", "content": tool_result_blocks})
                payload["messages"] = bedrock_messages
                # Reset for next round — stop_reason will be overwritten.
                stop_reason = None
            else:
                # No tool call (or tools disabled) — done.
                break

        # FEAT-524: no memory write — the bot persists the round.

        synthetic_response = {
            "output": {"message": {"role": "assistant", "content": [{"text": accumulated_text}]}},
            "stopReason": stop_reason,
            "usage": usage_dict,
        }
        _lc_stream_msg = AIMessageFactory.from_bedrock(
            response=synthetic_response,
            input_text=original_prompt,
            model=resolved_model,
            user_id=current_user_id.get(),
            session_id=current_session_id.get(),
            turn_id=turn_id,
            tool_calls=all_tool_calls,
        )

        # FEAT-550 §2.3/§2.4: attach the ledger report to the single terminal
        # AIMessage; forced termination sets stop_reason (finish_reason keeps
        # the provider's own value via `stop_reason` above).
        _bq_scope_s2 = current_budget_scope()
        if _bq_scope_s2 is not None:
            if _budget_forced:
                _lc_stream_msg.stop_reason = "budget_exhausted"
            _lc_stream_msg.metadata["token_budget"] = (await _bq_scope_s2.ledger.report()).model_dump()

        # FEAT-548: lifecycle event — AfterClientCallEvent (previously missing)
        _lc_s_usage = getattr(_lc_stream_msg, "usage", None)
        await self._emit_after_call(
            _lc_tc_s,
            client_name=self.client_name,
            model=resolved_model,
            duration_ms=(time.perf_counter() - _lc_t0_s) * 1000,
            input_tokens=getattr(_lc_s_usage, "input_tokens", None) if _lc_s_usage else None,
            output_tokens=getattr(_lc_s_usage, "output_tokens", None) if _lc_s_usage else None,
            finish_reason=stop_reason,
            usage=_lc_s_usage,
        )
        yield _lc_stream_msg

    @request_scoped_tools
    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any], tools: list | None = None) -> AIMessage:
        """Resume a suspended Bedrock tool-use execution.

        ``tools`` re-supplies the per-call tools of the suspended ``ask()``; they are not kept across the pause.


        Args:
            session_id: The session ID.
            user_input: The user's input, injected as the ``toolResult``
                content for the pending ``toolUseId``.
            state: The suspended state — ``messages`` (Bedrock-shaped, as
                captured by :meth:`ask`'s ``HumanInteractionInterrupt``
                path), ``tool_call_id``, and optional ``agent_name`` (model
                override).

        Returns:
            The :class:`AIMessage` produced once the resumed tool-use loop
            reaches a non-``tool_use`` stop reason.

        Note:
            FEAT-404 (U2/U4): unlike the five reference clients (Anthropic,
            OpenAI, Gemini, Groq, Grok), whose ``resume()`` carries no
            lifecycle instrumentation, Bedrock/Nova's ``resume()``
            deliberately DOES emit a full call-level lifecycle span
            (``BeforeClientCallEvent``/``AfterClientCallEvent``) plus
            per-round ``ClientRoundEvent``s and accumulated multi-round
            usage — the same four-part idiom as :meth:`ask`. This asymmetry
            is intentional (completeness over parity); do not remove it in
            a future consistency sweep.
        """
        # FEAT-1015 §2: resume() has no per-call limit argument (Non-Goals) —
        # resolve the client-level default before any lifecycle event or
        # request so an invalid value fails fast.
        _max_tool_rounds = self._resolve_max_iterations(None)
        await self._ensure_client()

        # Code-review fix (FEAT-302): copy rather than alias state["messages"]
        # — this method appends to bedrock_messages below (and again inside
        # the tool loop), so binding by reference would mutate the caller's
        # stored state in place. A retried resume() call against the same
        # saved state would otherwise accumulate stray entries from the
        # first attempt. Same pattern pre-exists in AnthropicClient.resume().
        # FEAT-550 §2.6: deep-copy (not a shallow list copy) so mutations to
        # individual message dicts never leak back into the caller's stored
        # suspended state either.
        bedrock_messages: List[Dict[str, Any]] = copy.deepcopy(state["messages"])
        tool_call_id = state["tool_call_id"]
        resolved_model = self._translate_model(state.get("agent_name", self.model or self.default_model))

        bedrock_messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "toolResult": {
                            "toolUseId": tool_call_id,
                            "content": [{"text": user_input}],
                        }
                    }
                ],
            }
        )

        all_tool_calls: List[ToolCall] = []
        turn_id = str(uuid.uuid4())

        payload: Dict[str, Any] = {
            "modelId": resolved_model,
            "messages": bedrock_messages,
            "inferenceConfig": self._inference_config(resolved_model),
        }
        tool_specs = self._prepare_tools()
        if tool_specs:
            payload["toolConfig"] = {"tools": tool_specs}

        # FEAT-404 (U2/U4): establish the call-level lifecycle span that
        # resume() previously lacked entirely (mirrors ask()'s 659-667).
        _lc_tc = self._emit_before_call(
            client_name=self.client_name,
            model=resolved_model,
            temperature=self.temperature,
            system_prompt=None,
            has_tools=bool(tool_specs),
            parent_trace=None,
        )
        _lc_t0 = time.perf_counter()

        result: Dict[str, Any] = {}
        content_blocks: List[Dict[str, Any]] = []

        # FEAT-404: per-round token usage accumulation across the tool loop
        # (same idiom as ask() — see TASK-2094). resume() has no fallback
        # branch, unlike ask().
        _lc_round_number = 0
        _lc_accumulated_usage: Optional[CompletionUsage] = None
        # FEAT-550: one call_id per resume() invocation; every physical
        # attempt reserves anew (spec §2.2/§2.4).
        _budget_call_id_r = str(uuid.uuid4())
        _budget_forced = False
        # FEAT-1015 §2: executed tool rounds so far, and True once the
        # tools-disabled round-limit synthesis turn has been dispatched.
        _executed_tool_rounds = 0
        _synthesis_dispatched = False

        while True:
            # FEAT-404: time this round's SDK call for the round event's
            # duration_ms.
            _lc_round_t0 = time.perf_counter()
            _budget_round_number_r = _lc_round_number + 1
            try:
                async with self._budgeted_attempt(
                    payload,
                    route="converse",
                    stream=False,
                    call_id=_budget_call_id_r,
                    round_number=_budget_round_number_r,
                    attempt_number=1,
                ) as _hr:
                    try:
                        result = await self._sdk_create(payload, handle=_hr)
                    except Exception:
                        await _hr.uncertain("dispatch_failed")
                        raise
                    await _hr.settle(result.get("usage"))
            except BudgetExhausted:
                result = await self._finalize_budgeted(
                    payload,
                    bedrock_messages=bedrock_messages,
                    content_blocks=content_blocks,
                    all_tool_calls=all_tool_calls,
                    call_id=_budget_call_id_r,
                    round_number=_budget_round_number_r,
                    resolved_model=resolved_model,
                    partial_text=self._partial_text_from_messages(bedrock_messages),
                )
                _budget_forced = True
                content_blocks = result.get("output", {}).get("message", {}).get("content", [])
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                _bq_scope = current_budget_scope()
                if _bq_scope is not None and (
                    result.get("stopReason") in ("tool_use", "max_tokens")
                    or any(isinstance(b, dict) and "toolUse" in b for b in content_blocks)
                ):
                    await _bq_scope.ledger.set_answer_complete(False)
                break
            except Exception as _lc_resume_exc:
                # FEAT-548 Finding #1: emit ClientCallFailedEvent
                await self._emit_failed_call_safe(
                    _lc_tc,
                    client_name=self.client_name,
                    model=resolved_model,
                    t0=_lc_t0,
                    exc=_lc_resume_exc,
                )
                raise
            _lc_round_number += 1
            _lc_round_duration_ms = (time.perf_counter() - _lc_round_t0) * 1000

            # FEAT-404: build this round's usage and accumulate. Rounds
            # where the provider reported no usage are skipped (accumulator
            # untouched); the round event still fires with usage=None.
            _lc_round_raw_usage = result.get("usage") or None
            if _lc_round_raw_usage:
                _lc_round_usage = CompletionUsage.from_bedrock(_lc_round_raw_usage)
                if _lc_accumulated_usage is None:
                    _lc_accumulated_usage = _lc_round_usage
                else:
                    # __add__ shallow-merges extra_usage right-hand-wins, so
                    # capture the pre-add cache counters before they are
                    # overwritten by this round's values (spec §2, U1).
                    _lc_prev_cache_read = _lc_accumulated_usage.extra_usage.get("cacheReadInputTokens", 0) or 0
                    _lc_prev_cache_write = _lc_accumulated_usage.extra_usage.get("cacheWriteInputTokens", 0) or 0
                    _lc_accumulated_usage = _lc_accumulated_usage + _lc_round_usage
                    # Re-sum the two cache counters explicitly so multi-round
                    # totals honour the ask() docstring semantics (spec §2,
                    # U1) instead of reporting only the last round's cache
                    # accounting.
                    _lc_accumulated_usage.extra_usage["cacheReadInputTokens"] = _lc_prev_cache_read + (
                        _lc_round_usage.extra_usage.get("cacheReadInputTokens", 0) or 0
                    )
                    _lc_accumulated_usage.extra_usage["cacheWriteInputTokens"] = _lc_prev_cache_write + (
                        _lc_round_usage.extra_usage.get("cacheWriteInputTokens", 0) or 0
                    )
            else:
                _lc_round_usage = None

            message = result.get("output", {}).get("message", {})
            content_blocks = message.get("content", [])

            if _synthesis_dispatched:
                # FEAT-1015 §2: the synthesis turn ends the loop whatever the
                # stop reason; its tool calls are never executed. An active
                # budget ledger is marked incomplete when tools remain.
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                _bq_scope = current_budget_scope()
                if _bq_scope is not None and (
                    result.get("stopReason") == "tool_use"
                    or any(isinstance(b, dict) and "toolUse" in b for b in content_blocks)
                ):
                    await _bq_scope.ledger.set_answer_complete(False)
                break

            if result.get("stopReason") == "tool_use":
                if _executed_tool_rounds >= _max_tool_rounds:
                    # FEAT-1015 §2: the limit of tool rounds has been executed
                    # and the model still asks for tools — discard this
                    # response (its usage above is already accumulated) and
                    # continue with one tools-disabled synthesis turn through
                    # the existing loop dispatch.
                    self.logger.warning(
                        "Bedrock resume(): max_iterations=%d reached; sending one tools-disabled synthesis turn.",
                        _max_tool_rounds,
                    )
                    payload = self._round_limit_payload(payload, all_tool_calls=all_tool_calls)
                    _synthesis_dispatched = True
                    continue
                tool_result_blocks = []
                _lc_round_tool_names: List[str] = []

                for block in content_blocks:
                    if "toolUse" not in block:
                        continue
                    tool_use = block["toolUse"]
                    tool_name = tool_use.get("name")
                    tool_input = tool_use.get("input", {})
                    tool_id = tool_use.get("toolUseId")

                    tc = ToolCall(id=tool_id, name=tool_name, arguments=tool_input)

                    try:
                        start_time = time.time()
                        tool_result = await self._execute_tool(tool_name, tool_input)
                        tc.result = tool_result
                        tc.execution_time = time.time() - start_time
                        tool_result_blocks.append(
                            {
                                "toolResult": {
                                    "toolUseId": tool_id,
                                    "content": [{"text": str(tool_result)}],
                                }
                            }
                        )
                    except Exception as e:
                        from parrot.core.exceptions import HumanInteractionInterrupt

                        from parrot.human.journal import HitlAuditUnavailable

                        if isinstance(e, HitlAuditUnavailable):
                            raise

                        if isinstance(e, HumanInteractionInterrupt):
                            e.session_id = session_id
                            e.messages = bedrock_messages + [{"role": "assistant", "content": content_blocks}]
                            e.tool_call_id = tool_id
                            e.agent_name = resolved_model
                            # FEAT-550 §2.6: merge the namespaced budget envelope
                            # into the interrupt's state so a resume() can reattach.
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
                        tool_result_blocks.append(
                            {
                                "toolResult": {
                                    "toolUseId": tool_id,
                                    "content": [{"text": str(e)}],
                                    "status": "error",
                                }
                            }
                        )

                    all_tool_calls.append(tc)
                    _lc_round_tool_names.append(tool_name)

                _executed_tool_rounds += 1

                # FEAT-404: emit ClientRoundEvent after tool execution for
                # this round (mirrors ask(), TASK-2094).
                self._emit_round_event(
                    _lc_tc,
                    client_name=self.client_name,
                    model=resolved_model,
                    round_number=_lc_round_number,
                    usage=_lc_round_usage,
                    raw_usage=_lc_round_raw_usage,
                    tool_calls=_lc_round_tool_names,
                    duration_ms=_lc_round_duration_ms,
                )

                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                bedrock_messages.append({"role": "user", "content": tool_result_blocks})
                payload["messages"] = bedrock_messages
            else:
                bedrock_messages.append({"role": "assistant", "content": content_blocks})
                break

        ai_message = AIMessageFactory.from_bedrock(
            response=result,
            input_text="[Resumed Conversation]",
            model=resolved_model,
            session_id=session_id,
            turn_id=turn_id,
            tool_calls=all_tool_calls,
        )

        # FEAT-1015 §2 (G4): the marker belongs only to an answer produced by
        # the round-limit synthesis response; budget-forced termination takes
        # precedence and never carries it.
        if _synthesis_dispatched and not _budget_forced:
            ai_message.metadata["max_iterations_reached"] = True

        # FEAT-404: replace the last-round-only usage with the accumulated
        # multi-round total. For single-round resumes (no further tool
        # use), the accumulated total equals the last (only) round's usage.
        if _lc_accumulated_usage is not None:
            if _lc_round_number > 1:
                _lc_accumulated_usage.extra_usage["rounds"] = _lc_round_number
            ai_message.usage = _lc_accumulated_usage

        # FEAT-550 §2.3: every budgeted resume answer carries the ledger's report.
        _bq_scope_r = current_budget_scope()
        if _bq_scope_r is not None:
            if _budget_forced:
                ai_message.stop_reason = "budget_exhausted"
            ai_message.metadata["token_budget"] = (await _bq_scope_r.ledger.report()).model_dump()

        _lc_usage = ai_message.usage
        await self._emit_after_call(
            _lc_tc,
            client_name=self.client_name,
            model=resolved_model,
            duration_ms=(time.perf_counter() - _lc_t0) * 1000,
            input_tokens=getattr(_lc_usage, "input_tokens", None) if _lc_usage else None,
            output_tokens=getattr(_lc_usage, "output_tokens", None) if _lc_usage else None,
            finish_reason=ai_message.stop_reason,
            usage=_lc_usage,
        )
        return ai_message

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
        """Lightweight stateless invocation for BedrockConverseClient.

        A single ``converse()`` call — no retry, no conversation history, no
        prompt builder. Uses schema-in-system-prompt for structured output
        (Bedrock-native ``outputConfig.textFormat`` support is added in
        Module 5 / TASK-1746).

        Args:
            prompt: User prompt.
            output_type: Pydantic model or dataclass to parse the response
                into.
            structured_output: Full :class:`StructuredOutputConfig`; takes
                precedence over ``output_type``.
            model: Model override. Falls back to an explicitly selected
                ``self.model``, then ``_lightweight_model``.
            system_prompt: System prompt override.
            max_tokens: Maximum completion tokens.
            temperature: Sampling temperature.
            use_tools: Whether to inject registered tools.
            tools: Additional tool definitions (unused — registered tools
                are always sourced from the tool manager; kept for
                interface parity with other clients).

        Returns:
            :class:`InvokeResult` with parsed output.

        Raises:
            InvokeError: On provider errors.
        """
        try:
            await self._ensure_client()

            resolved_prompt = self._resolve_system_prompt(self._resolve_invoke_system_prompt(system_prompt))
            config = self._build_invoke_structured_config(output_type, structured_output)
            resolved_model = self._translate_model(self._resolve_invoke_model(model))
            max_tokens = self._resolve_max_tokens(max_tokens, resolved_model, for_invoke=True)

            if config:
                resolved_prompt += "\n\n" + config.format_schema_instruction()

            payload: Dict[str, Any] = {
                "modelId": resolved_model,
                "messages": [{"role": "user", "content": [{"text": prompt}]}],
                "system": [{"text": resolved_prompt}],
                "inferenceConfig": self._inference_config(resolved_model, max_tokens, temperature),
            }

            if use_tools:
                tool_defs = self._prepare_tools()
                if tool_defs:
                    payload["toolConfig"] = {"tools": tool_defs}

            _budget_forced = False
            try:
                async with self._budgeted_attempt(
                    payload,
                    route="converse",
                    stream=False,
                    call_id=str(uuid.uuid4()),
                    round_number=1,
                    attempt_number=1,
                ) as _hi:
                    try:
                        result = await self._sdk_create(payload, handle=_hi)
                    except Exception:
                        await _hi.uncertain("dispatch_failed")
                        raise
                    await _hi.settle(result.get("usage"))
            except BudgetExhausted:
                # invoke() is a single-shot call: the frame is the payload
                # without tools; owner finalization still applies (spec §2.3).
                try:
                    result = await self._finalize_budgeted(
                        payload,
                        bedrock_messages=payload["messages"],
                        content_blocks=[],
                        all_tool_calls=[],
                        call_id=str(uuid.uuid4()),
                        round_number=1,
                        resolved_model=resolved_model,
                        partial_text="",
                    )
                    _budget_forced = True
                except BudgetExhausted as bx2:
                    _scope = current_budget_scope()
                    _report = bx2.report or {}
                    partial = _report.pop("partial_text", "") or ""
                    usage = CompletionUsage()
                    invoke_result = InvokeResult(
                        output=partial,
                        output_type=None,
                        model=resolved_model,
                        usage=usage,
                        raw_response=None,
                    )
                    if _scope is not None:
                        invoke_result.budget_report = (await _scope.ledger.report()).model_dump()
                    return invoke_result

            raw_text = "".join(
                block.get("text", "")
                for block in result.get("output", {}).get("message", {}).get("content", [])
                if "text" in block
            )

            output: Any = raw_text
            if config and not _budget_forced:
                # Known-truncated output must not reach a custom parser either.
                self._raise_if_truncated(self._extract_finish_reason(result), model=resolved_model)
                if config.custom_parser:
                    output = config.custom_parser(raw_text)
                else:
                    output = await self._parse_structured_output(
                        raw_text,
                        config,
                        finish_reason=self._extract_finish_reason(result),
                        model=resolved_model,
                    )

            usage = CompletionUsage.from_bedrock(result.get("usage", {}))

            invoke_result = self._build_invoke_result(
                output if not _budget_forced else raw_text,
                None if _budget_forced else output_type,
                resolved_model,
                usage,
                result,
            )
            _bq_scope_i = current_budget_scope()
            if _bq_scope_i is not None:
                invoke_result.budget_report = (await _bq_scope_i.ledger.report()).model_dump()
            return invoke_result
        except BudgetError:
            raise
        except InvokeError:
            raise
        except Exception as exc:
            raise self._handle_invoke_error(exc) from exc


class BedrockConverseClient(BedrockConverseBase):
    """Client for AWS Bedrock's native Converse API — non-Nova families.

    Thin :class:`BedrockConverseBase` subclass carrying only the
    family-specific defaults (Claude/Llama/Mistral/... on Bedrock). All
    behavior (``ask``/``ask_stream``/``resume``/``invoke``, credential
    resolution, guardrails, structured output) is inherited unchanged from
    :class:`BedrockConverseBase` — this class's public surface is
    byte-compatible with the pre-FEAT-315 monolithic implementation.
    """

    client_type: str = "bedrock-converse"
    client_name: str = "bedrock-converse"

    # FEAT-523 folder-convention attributes (read by LLMFactory).
    provider_keys: tuple[str, ...] = ("bedrock-converse",)
    models: type[Enum] = AmazonModel
    deprecated_models: dict = RETIRED_MODELS

    _default_model: str = "claude-sonnet-4-5"
    _fallback_model: str = "claude-haiku-4-5"
    _lightweight_model: str = "claude-haiku-4-5-20251001"
    # FEAT-181: minimum token count for provider-side prompt caching
    # (Bedrock Anthropic models share Anthropic's 1024-token threshold).
    _min_cache_tokens: int = 1024

    # This client fronts several model families at once, and Bedrock REJECTS an
    # over-cap max_tokens ("The maximum tokens you requested exceeds the model
    # limit of N") rather than clamping. The class default is therefore the
    # smallest cap measured across the families in routine use, and the table
    # below lifts the individual models that accept more.
    _default_max_tokens: int = 16384

    # Measured 2026-09-03 in us-east-1 by walking max_tokens up per model until
    # Converse rejected the request. Keyed by fragment, so one entry matches
    # both the public name and the geo-prefixed Bedrock id
    # (claude-opus-5 / us.anthropic.claude-opus-5).
    _model_max_tokens: Dict[str, int] = {
        "claude-opus-5": 65536,
        "claude-sonnet-5": 65536,
        "gpt-oss-120b": 65536,
        "claude-haiku-4-5": 32768,
        "deepseek.r1": 32768,
        "qwen3-coder-30b": 65536,
        "qwen3-32b": 16384,
    }
