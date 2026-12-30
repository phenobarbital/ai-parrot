"""
AgentTalk - HTTP Handler for Agent Conversations
=================================================
Provides a flexible HTTP interface for talking with agents/bots using the ask() method
with support for multiple output modes and MCP server integration.
"""

from __future__ import annotations
import hashlib
import contextlib
import json
import re
from typing import AsyncIterator, Awaitable, Callable, Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING
import tempfile
import os
import time
import inspect
import uuid
import asyncio
from contextlib import nullcontext
from aiohttp import web
import pandas as pd
from pydantic import BaseModel, ValidationError
from datamodel.parsers.json import json_encoder  # noqa  pylint: disable=E0611
from rich.panel import Panel
from navconfig.logging import logging
from navigator_session import SessionData, get_session
from navigator_session.conf import SESSION_STORAGE
from navigator_auth.decorators import is_authenticated, user_session

try:
    from navigator_auth.abac.decorators import requires_permission
    from navigator_auth.abac.policies.resources import ResourceType

    _PBAC_DECORATORS_AVAILABLE = True
except ImportError:
    _PBAC_DECORATORS_AVAILABLE = False
    requires_permission = None
    ResourceType = None
from navigator.views import BaseView
from parrot.handlers.caller_context import with_request_caller
from ..bots.abstract import AbstractBot
from ..memory.hydration import HydrationUnavailableError, SessionDeletedError
from ..memory.dream.models import brain_admin_grant
from ..bots.search import WebSearchAgent
from ..models.responses import AIMessage, AgentResponse
from ..models.datasets import DatasetContextRequest
from ..outputs import OutputMode, OutputFormatter
from ..mcp.integration import MCPServerConfig
from ..mcp.transports.websocket import PUBLIC_ONLY_ATTR
from ..tools.context_bound import local_attributes, tool_manager_targets
from ..tools.manager import ToolManager, get_toolkit_owner
from ..tools.dataset_manager.config import CONTEXT_NAME_PATTERN
from .client_input import is_mcp_server_mutation, restrict_llm_override, sanitize_search_params
from .dataset_policy import POLICY_ERROR_MESSAGE, DatasetPolicyError, filter_datasets_for_request
from . import session_mcp
from .user_objects import UnknownDatasetContextError, UserObjectsHandler
from .uploads import SafeUploadMixin
from .scope import resolve_request_tenant, get_scope_resolver
from .agent_rate_limit import enforce_agent_talk_rate_limit
from .navigator_access import (
    ToolGate,
    authorize_protected_action,
    filter_protected_resources,
    method_invocation_action,
)
from parrot.tools.manager import protected_dispatch
from .agenttalk_cors import AgentTalkCorsMixin
from ..mcp.registry import get_factory_map as _get_factory_map
from .mcp_persistence import MCPPersistenceService as _MCPPersistenceService
from .toolkit_persistence import ToolkitConfigService
from parrot.auth.credentials import AuthRequiredPayload, CredentialRequired
from ..auth.exceptions import AuthorizationRequired
from parrot.auth.oauth2.models import AuthRequiredEnvelope
from parrot.auth.pending import collect_auth_requirements
from parrot.auth.retry_safety import current_turn_tracker, track_turn
from parrot.security.vault_utils import retrieve_vault_credential
from parrot.tools.spec import agent_tooling_ref, hydrate_params
from parrot.human.ingress import HitlMessageContext, hitl_message_scope
from parrot.human.journal import HitlAuditUnavailable
from parrot.observability.turn import current_turn_recorder

# Canonical PBAC EvalContext builder (FEAT-446) — single source of truth.
from parrot.auth.eval_context import build_eval_context as _core_build_eval_context

# Backend-independent session identity resolution (see module docstring).
from parrot.auth.session_identity import resolve_user_id
from parrot.auth.context import UserContext

# FEAT-204: HumanInteractionInterrupt lives in core.exceptions (no parrot.human dependency)
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import find_public_error
from parrot.core.events.lifecycle import (
    AfterToolCallEvent,
    BeforeToolCallEvent,
    ToolCallFailedEvent,
    get_global_registry,
)
from parrot.core.events.lifecycle.turn_scope import in_turn_scope, turn_scope as lifecycle_turn_scope
from .stream import _tool_event_frame
from .connection_events import KEEPALIVE_SECONDS

if TYPE_CHECKING:
    from ..manager import BotManager
    from ..manager.scoped import ScopedBotEntry
    from parrot.auth.permission import PermissionContext

# FEAT-146: Web HITL ContextVar helpers
from .web_hitl import set_current_web_session, reset_current_web_session

_BACKGROUND_AGENT_REQUESTS: set[asyncio.Task[web.Response]] = set()

# ---------------------------------------------------------------------------
# FEAT-204: PausedEnvelope — structured HTTP-200 reply for HITL suspend
# ---------------------------------------------------------------------------

#: Default TTL (seconds) for a suspended HITL interaction when neither the
#: HITL manager nor the interaction object is available.
#: 7200s = HumanToolInput default timeout (2h) + 60s buffer.
_DEFAULT_HITL_SUSPEND_TTL: int = 7260


class PausedEnvelope(BaseModel):
    """HTTP-200 structured reply returned by AgentTalk when a SUSPEND tool raises
    HumanInteractionInterrupt.

    Modelled on AuthRequiredEnvelope — the frontend detects ``status == "paused"``
    and renders the appropriate HITL widget for the interaction type.

    Attributes:
        status: Discriminator literal — always ``"paused"``.
        turn_id: Correlation ID wrapping interaction_id (shared with resume path).
        interaction_id: UUID of the pending HumanInteraction in Redis.
        interaction_type: Interaction type string (e.g. ``"single_choice"``).
        question: The question posed to the human.
        context: Optional short background shown above the question.
        options: For choice-type interactions — list of option dicts.
        form_schema: For form-type interactions — JSON Schema dict.
        default_response: Default value if the human does not respond in time.
        deadline: ISO-8601 absolute expiry derived from the interaction TTL.
        source_agent: Name of the agent that raised the interrupt.
    """

    status: str = "paused"
    turn_id: str
    interaction_id: str
    interaction_type: str
    question: str
    context: Optional[str] = None
    options: Optional[list] = None
    form_schema: Optional[Dict[str, Any]] = None
    default_response: Any = None
    deadline: Optional[str] = None
    source_agent: Optional[str] = None
    delivery_id: str | None = None


def _suggestions_payload(message: Any) -> Optional[list[dict[str, Any]]]:
    """JSON-ready follow-up chips (FEAT-752), or None when absent/empty so the key is omitted."""
    chips = getattr(message, "suggestions", None)
    if not chips:
        return None
    return [c.model_dump(mode="json") if hasattr(c, "model_dump") else dict(c) for c in chips]


def _sse_frame(event: str, data: Any) -> bytes:
    """Return one Server-Sent Events frame as UTF-8 bytes.

    ``data`` is serialized with ``json_encoder``, which emits a single line, so a newline inside a
    text chunk can never split the frame (FEAT-952).
    """
    return f"event: {event}\ndata: {json_encoder(data)}\n\n".encode("utf-8")


def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:
    """Return ``(payload, omitted_reason)`` for the final stream envelope (FEAT-970).

    ``(None, None)`` when ``message.data`` is None. A DataFrame becomes a list of records and a
    Pydantic model its ``model_dump(mode="json")``; any other value is returned as is. The payload
    is trial-encoded with ``json_encoder``; when that raises, returns
    ``(None, "not_serializable")``. Never raises.

    DataFrame column labels are normalized to strings; if normalization would
    create duplicate column names, the data is omitted to prevent data loss.
    The original DataFrame is never mutated.
    """
    data = getattr(message, "data", None)
    if data is None:
        return None, None
    try:
        if isinstance(data, pd.DataFrame):
            # Normalize column labels to strings, detecting collisions
            original_columns = list(data.columns)
            string_columns = [str(c) for c in original_columns]
            if len(string_columns) != len(set(string_columns)):
                # Collision detected: omit data to prevent loss
                return None, "not_serializable"
            # Create a view with string column labels without mutating original
            if string_columns != original_columns:
                frame_view = data.set_axis(string_columns, axis=1)
            else:
                frame_view = data
            payload: Any = frame_view.to_dict(orient="records")
        elif isinstance(data, BaseModel):
            payload = data.model_dump(mode="json")
        else:
            payload = data
        json_encoder(payload)
    except Exception:  # noqa: BLE001 - a bad data value must never break a streamed turn
        return None, "not_serializable"
    return payload, None


def _public_error(exc: BaseException) -> Optional[dict[str, Any]]:
    """Return ``{"error", "code", "details"}`` for the ``PublicAgentError`` that
    ``parrot.exceptions.find_public_error`` finds in ``exc`` (precedence included); None when there
    is none. ``details`` that ``json_encoder`` cannot serialize become ``{}`` and a warning is logged.
    Never raises."""
    found = find_public_error(exc)
    if found is None:
        return None
    details: Any = found.details
    try:
        json_encoder(details)
    except Exception:  # noqa: BLE001 - bad details must never break error delivery
        logging.getLogger(__name__).warning(
            "Public error %r has details that cannot be serialized; sending {}", found.code
        )
        details = {}
    return {"error": found.message, "code": found.code, "details": details}


_SSE_PUMP_STOP_TIMEOUT = 5.0


@contextlib.asynccontextmanager
async def _sse_tool_events(
    stream_resp: web.StreamResponse,
    turn_id: str,
    *,
    transport: asyncio.Transport | None = None,
    detach: asyncio.Event | None = None,
) -> AsyncIterator[Callable[[], Awaitable[None]]]:
    """Stream the turn's tool lifecycle events as ``tool_event`` SSE frames, in real time.

    On enter: subscribes ``BeforeToolCallEvent`` / ``AfterToolCallEvent`` / ``ToolCallFailedEvent`` on
    ``get_global_registry()``, sets a lifecycle ``turn_scope`` for the body, and starts one background
    task that writes ``_sse_frame("tool_event", _tool_event_frame(event, turn_id=turn_id, seq=n)["data"])``
    for each event (``seq`` starts at 1 and increases by 1 per frame). When no event arrives for
    ``KEEPALIVE_SECONDS`` the task writes the comment ``b": keep-alive\\n\\n"`` instead.

    The scope is keyed by a server-minted id, never by ``turn_id``: that value comes from the client, so two
    requests sharing it would otherwise receive each other's tool names and arguments. A call's end event
    can be dispatched before its start event (the start is scheduled, the end is awaited), so it is held
    until the start has been published.

    Yields ``flush``: an awaitable callable that lets pending dispatch tasks run (three
    ``asyncio.sleep(0)`` turns), waits until every queued event has been written, and stops the task.
    After ``flush()`` returns no further ``tool_event`` frame or keep-alive is written.

    Normal and error exits stop the task with a sentinel, allowing its active write to finish.
    On timeout or cancellation the transport is aborted before the pump is cancelled.
    When the body fails, its exception propagates even if the final flush fails; if the client cancels during
    that flush, the body's exception is logged here because it can no longer reach the caller.
    Every exit removes the three subscriptions. A failed frame write is logged and ends the task; it never raises into the stream loop.

    When ``detach`` is set (FEAT-973: the client left), the writer task writes nothing more (no
    ``tool_event``, no keep-alive) and ends at its next wake-up, ``_publish`` drops events instead of
    queueing them, and ``flush`` writes nothing; the subscriptions stay until the context exits.
    """
    logger = logging.getLogger(__name__)
    registry = get_global_registry()
    queue: asyncio.Queue[Dict[str, Any] | None] = asyncio.Queue()
    seq = 0
    started: set[str] = set()
    early: Dict[str, Any] = {}  # call id -> end event dispatched ahead of its start

    def _publish(event: Any) -> None:
        nonlocal seq
        if detach is not None and detach.is_set():
            return
        seq += 1
        # The shared wire formatter replaces failed-tool exception text before
        # the event reaches any AgentTalk SSE response.
        queue.put_nowait(_tool_event_frame(event, turn_id=turn_id, seq=seq)["data"])

    async def _enqueue(event: Any) -> None:
        call_id = event.trace_context.span_id
        if isinstance(event, BeforeToolCallEvent):
            started.add(call_id)
            _publish(event)
            if call_id in early:
                _publish(early.pop(call_id))
        elif call_id in started:
            _publish(event)
        else:
            early[call_id] = event

    async def _pump() -> None:
        while True:
            queued = False
            try:
                async with asyncio.timeout(KEEPALIVE_SECONDS):
                    data = await queue.get()
                queued = True
                if data is None:
                    queue.task_done()
                    return
                frame = _sse_frame("tool_event", data)
            except TimeoutError:
                frame = b": keep-alive\n\n"
            if detach is not None and detach.is_set():
                # FEAT-973 M4: the client left — write nothing more (no tool_event, no keep-alive).
                if queued:
                    queue.task_done()
                return
            try:
                await stream_resp.write(frame)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - response failure ends this writer
                logging.getLogger(__name__).warning("SSE tool_event write failed for turn %s: %s", turn_id, exc)
                return
            finally:
                if queued:
                    queue.task_done()

    scope_id = uuid.uuid4().hex
    predicate = in_turn_scope(scope_id)
    sub_ids = [
        registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate),
        registry.subscribe(AfterToolCallEvent, _enqueue, where=predicate),
        registry.subscribe(ToolCallFailedEvent, _enqueue, where=predicate),
    ]
    pump = asyncio.create_task(_pump())

    stopping = False

    def abort() -> None:
        """Retire the connection before cancelling a potentially shared drain waiter."""
        stream_resp.force_close()
        if transport is not None:
            # close() would wait for the write buffer to drain, which a stalled peer never allows.
            transport.abort()
        pump.cancel()

    async def _abort_and_reap() -> None:
        """Abort the connection and the writer task, then wait for the task without raising its outcome."""
        abort()
        await asyncio.gather(pump, return_exceptions=True)

    async def stop() -> None:
        """Let the current write and queued frames finish, with bounded cleanup."""
        nonlocal stopping
        if not stopping:
            stopping = True
            queue.put_nowait(None)
        try:
            done, _ = await asyncio.wait({pump}, timeout=_SSE_PUMP_STOP_TIMEOUT)
        except asyncio.CancelledError:
            await _abort_and_reap()
            raise
        if not done:
            await _abort_and_reap()
            raise TimeoutError("SSE tool-event writer did not finish before shutdown")
        await pump

    async def flush() -> None:
        """Flush queued lifecycle events and stop their writer task."""
        for _ in range(3):
            await asyncio.sleep(0)
        while early:
            _publish(early.pop(next(iter(early))))
        await stop()

    try:
        with lifecycle_turn_scope(scope_id):
            yield flush
        if not pump.done():
            await flush()
    except asyncio.CancelledError:
        await _abort_and_reap()
        raise
    except BaseException as body_error:
        try:
            if not pump.done():
                # Provider failures can precede scheduled lifecycle dispatch.
                # Keep subscriptions alive until those events reach the writer.
                await flush()
        except asyncio.CancelledError:
            logger.error("Stream failed for turn %s before client cancellation", turn_id, exc_info=body_error)
            await _abort_and_reap()
            raise
        except Exception:  # noqa: BLE001 - a secondary failure must not replace the body's exception
            logger.warning("SSE tool-event flush failed after a stream error for turn %s", turn_id, exc_info=True)
        raise
    finally:
        for sid in sub_ids:
            registry.unsubscribe(sid)


def _auth_required_from(pending: List[AuthRequiredPayload]) -> Optional[AuthRequiredPayload]:
    """Return the first needs-auth payload collected during the current turn."""
    return pending[0] if pending else None


def _ignore_dataset_change() -> None:
    """DatasetManager change callback that does nothing, used while a request rewires a session DatasetManager."""


def _repl_access_revision(
    permission_context: Optional["PermissionContext"], dataset_context: Optional[str], dataset_manager: Any
) -> Optional[str]:
    """Digest what authorizes a REPL turn, or return ``None`` when it cannot be read reliably."""
    if permission_context is None:
        return None
    try:
        session = permission_context.session
        claims = session.metadata or {}
        payload = {
            "tenant": session.tenant_id,
            "roles": sorted(session.roles),
            "groups": sorted(claims.get("groups") or []),
            "programs": sorted(claims.get("programs") or []),
            "context": dataset_context,
            "sources": sorted(dataset_manager.list_dataframes()) if dataset_manager else [],
        }
        canonical = json.dumps(payload, sort_keys=True, default=str).encode()
    except Exception:  # noqa: BLE001 - an incomplete authorization view must keep the turn on private scope
        return None
    return hashlib.sha256(canonical).hexdigest()


def _resume_session(agent: Any, authorized_bot: Any, session_id: str, user_id: str) -> Any:
    """Reuse the already authorized session, or open the default one.

    Args:
        agent: Agent whose turn is being resumed.
        authorized_bot: Bot bound by the trusted-identity session, or ``None``.
        session_id: Suspended session identifier.
        user_id: Suspended user identifier.

    Returns:
        An async context manager yielding the bot to resume.
    """
    if authorized_bot is not None:
        return nullcontext(authorized_bot)
    return agent.session(session_id=session_id, user_id=user_id, authorized_identity=None)


@is_authenticated()
@user_session()
class AgentTalk(AgentTalkCorsMixin, SafeUploadMixin, BaseView):
    """
    AgentTalk Handler - Universal agent conversation interface.

    Endpoints:
        PATCH /api/v1/agents/chat/{agent_id} - Configure tools/MCP servers (session-scoped)
        POST /api/v1/agents/chat/{agent_id} - Main chat endpoint with format negotiation

    Features:
    - POST to /api/v1/agents/chat/{agent_id} to interact with agents
    - PATCH to /api/v1/agents/chat/{agent_id} to configure tools/MCP servers
    - Uses BotManager to retrieve the agent
    - Supports multiple output formats (JSON, HTML, Markdown, Terminal)
    - Session-scoped ToolManager: PATCH persists tools under '{agent_id}_tool_manager'
    - POST temporarily swaps user's ToolManager onto the agent and restores it after
    - Leverages OutputMode for consistent formatting
    - Session-based conversation management
    """

    _logger_name: str = "Parrot.AgentTalk"
    _user_objects_handler: UserObjectsHandler = None

    @property
    def user_objects_handler(self) -> UserObjectsHandler:
        """Lazy-initialized UserObjectsHandler for session-scoped managers."""
        if self._user_objects_handler is None:
            logger = getattr(self, "logger", None)
            self._user_objects_handler = UserObjectsHandler(logger=logger)
        return self._user_objects_handler

    def post_init(self, *args, **kwargs):
        self.logger = logging.getLogger(self._logger_name)
        self.logger.setLevel(logging.DEBUG)

    async def _check_pbac_agent_access(
        self,
        agent_id: str,
        action: str = "agent:chat",
    ) -> web.Response | None:
        """Solo una autorización explícita permite continuar con el agente.

        Delegates to :func:`authorize_protected_action` with the resolved agent and
        the received action, using the identity bound to this request only. Returns
        ``None`` only when the PDP grants the action explicitly. Every denial and
        every failure (missing identity, scope, PDP or malformed decision) returns a
        sanitized :class:`web.Response`, so the caller never reaches the agent session.
        Exception text is never sent to the client.

        Args:
            agent_id: The agent identifier extracted from the URL route.
            action: The protected action string (e.g. ``"agent:chat"``).

        Returns:
            ``None`` when access is explicitly granted; otherwise a sanitized
            :class:`web.Response` with status 401, 403 or 503.
        """
        try:
            self._turn_context = await authorize_protected_action(self.request, action=action, resource_name=agent_id)
        except web.HTTPException as exc:
            status = exc.status if exc.status in (401, 503) else 403
        except ValueError:
            # An action outside the protected set is never an implicit grant.
            status = 403
        except Exception:  # noqa: BLE001 - any authorization failure fails closed
            status = 503
        else:
            return None

        self.logger.warning(
            "PBAC agent access not granted: agent=%s action=%s status=%s",
            agent_id,
            action,
            status,
        )
        messages = {
            401: ("Unauthorized", "Navigator authentication is required"),
            403: ("Access Denied", "Access denied"),
            503: ("Service Unavailable", "Navigator authorization is temporarily unavailable"),
        }
        error, reason = messages[status]
        return self.json_response({"error": error, "reason": reason}, status=status)

    async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:
        """Keep in *tool_manager* only the tools the current request may execute.

        Identity, delegated scopes and PDP availability are checked first, then every
        tool needs an explicit ``tool:execute`` grant. All decisions are taken before
        the first removal, so a failure never leaves a partially filtered manager.

        Args:
            tool_manager: Session-scoped ToolManager to filter in-place.

        Raises:
            web.HTTPUnauthorized: Navigator identity evidence is invalid.
            web.HTTPForbidden: Membership or delegated scope is insufficient.
            web.HTTPServiceUnavailable: The decision could not be evaluated.
        """
        try:
            tool_names = tool_manager.list_tools()
            if not tool_names:
                return
            # Admission only: a denial here is about the caller, not about one tool.
            await filter_protected_resources(self.request, action="tool:execute", resource_names=())
            denied = []
            for tool_name in tool_names:
                try:
                    await authorize_protected_action(self.request, action="tool:execute", resource_name=tool_name)
                except web.HTTPForbidden:
                    denied.append(tool_name)
            if denied:
                self.logger.info("PBAC filtered %d tools for user", len(denied))
                self.logger.debug("PBAC denied tools: %s", denied)
                for tool_name in denied:
                    tool_manager.remove_tool(tool_name)
        except web.HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - an unfiltered manager is never used
            self.logger.error("PBAC tool filtering failed (fail-closed): %s", type(exc).__name__)
            raise web.HTTPServiceUnavailable(reason="Navigator authorization is temporarily unavailable") from exc

    async def _sync_brain_admin_tools(self, agent: Any, tool_manager: "ToolManager") -> None:
        """Mount the agent's BrainAdminToolkit on the session ToolManager only when PBAC allows it.

        Allowed  -> every brain_admin_* tool is registered (idempotent).
        Anything else (denied, no Guardian/PDP, no brain_service, any exception) -> every
        brain_admin_* tool is removed. Never raises.

        Args:
            agent: The resolved bot; its ``brain_service`` (FEAT-892 mixin) may be absent or None.
            tool_manager: Session-scoped ToolManager (never the agent's own manager).
        """
        brain_admin_grant.set(False)
        prefix = "brain_admin_"
        allowed = False
        toolkit = None

        def strip_brain_admin_tools() -> None:
            """Remove all brain administrator tools, keeping the request fail-closed."""
            try:
                names = [name for name in tool_manager.list_tools() if name.startswith(prefix)]
            except Exception as exc:  # noqa: BLE001 - fail closed, never break the request
                self.logger.warning("Brain admin tool cleanup failed (fail-closed): %s", exc)
                return
            for name in names:
                try:
                    tool_manager.remove_tool(name)
                except Exception as exc:  # noqa: BLE001 - fail closed, never break the request
                    self.logger.warning("Brain admin tool removal failed for %s: %s", name, exc)

        try:
            service = getattr(agent, "brain_service", None)
            guardian = self.request.app.get("security")
            if (
                service is not None
                and guardian is not None
                and hasattr(guardian, "filter_resources")
                and _PBAC_DECORATORS_AVAILABLE
            ):
                toolkit = service.admin_toolkit()
                names = [tool.name for tool in toolkit.get_tools_sync()]
                filtered = await guardian.filter_resources(
                    resources=names,
                    request=self.request,
                    resource_type=ResourceType.TOOL,
                    action="tool:execute",
                )
                allowed = bool(names) and not (set(names) & set(filtered.denied or ()))
        except Exception as exc:  # noqa: BLE001 - fail closed, never break the request
            self.logger.warning("Brain admin tool check failed (fail-closed): %s", exc)
            allowed = False

        if allowed:
            try:
                tool_manager.register_toolkit(toolkit)
                brain_admin_grant.set(True)
                return
            except Exception as exc:  # noqa: BLE001 - strip partial registrations
                self.logger.error("Brain admin tool registration failed (fail-closed): %s", exc)

        strip_brain_admin_tools()

    async def _filter_datasets_for_user(self, dataset_manager: Any) -> list[str]:
        """Remove from a session catalog the datasets PBAC denies to the current user.

        Args:
            dataset_manager: Session DatasetManager, filtered in place.

        Returns:
            The names removed.

        Raises:
            DatasetPolicyError: The configured policy could not be evaluated (fail closed).
        """
        return await filter_datasets_for_request(dataset_manager, self.request, self.logger)

    async def _filter_mcp_servers_for_user(self, mcp_server_configs: list) -> list:
        """Return only the MCP server configs the current request may connect to.

        Must run before any connection: a config that is not explicitly allowed,
        including one without a usable name, is never returned.

        Args:
            mcp_server_configs: List of MCP server configs (mappings or objects with ``name``).

        Returns:
            The explicitly allowed configs.

        Raises:
            web.HTTPUnauthorized: Navigator identity evidence is invalid.
            web.HTTPForbidden: Membership or delegated scope is insufficient.
            web.HTTPServiceUnavailable: The decision could not be evaluated.
        """
        if not mcp_server_configs:
            return mcp_server_configs
        return await session_mcp.filter_mcp_servers(
            self.request,
            mcp_server_configs,
            admit=filter_protected_resources,
            build_context=self._build_eval_context,
            resource_type=ResourceType.MCP,
            logger=self.logger,
        )

    async def _session_identity(self) -> Optional["PermissionContext"]:
        """Identity ``agent.session()`` evaluates instead of the HTTP session (FEAT-975).

        Default ``None`` (the HTTP session decides, as before). A host subclass that has already
        authorized the caller (e.g. ReportBuilder's DesignTalk) overrides it. Never derive it from
        the request body, query string or headers.
        """
        return None

    async def _build_eval_context(self) -> Any:
        """Build an EvalContext from the current request session.

        Delegates to the canonical
        ``parrot.auth.eval_context.build_eval_context`` helper (FEAT-446).

        Returns an :class:`~navigator_auth.abac.context.EvalContext` or
        ``None`` if the session is unavailable or EvalContext cannot be
        imported.
        """
        return await _core_build_eval_context(self.request)

    def _get_output_format(self, data: Dict[str, Any], qs: Dict[str, Any]) -> str:
        """
        Determine the output format from request.

        Priority:
        1. Explicit 'output_format' in request body or query string
        2. Content-Type header from Accept header
        3. Default to 'json'

        Args:
            data: Request body data
            qs: Query string parameters

        Returns:
            Output format string: 'json', 'html', 'markdown', or 'text'
        """
        # Check explicit output_format parameter
        if output_format := data.pop("output_format", None) or qs.get("output_format"):
            return output_format.lower()

        # Check Accept header - prioritize JSON
        accept_header = self.request.headers.get("Accept", "application/json")

        if "application/json" in accept_header:
            return "json"
        elif "text/html" in accept_header:
            return "html"
        elif "text/markdown" in accept_header:
            return "markdown"
        elif "text/plain" in accept_header:
            return "text"
        else:
            return "json"

    def _resolve_stream_format(self, stream_format: Any) -> str:
        """Return the stream framing for this request: ``"chunked"`` or ``"sse"``.

        ``stream_format`` is the value popped from the request body. A string is compared
        case-insensitively: ``"sse"`` → ``"sse"``, ``"chunked"`` → ``"chunked"``. ``None`` falls back to
        the ``Accept`` header: a ``text/event-stream`` media range with ``q`` above 0 → ``"sse"``,
        otherwise ``"chunked"``. The body value wins over the header.

        Raises:
            ValueError: ``stream_format`` is neither ``None`` nor one of the two names (request input —
                the caller answers HTTP 400). The message never repeats the client value.
        """
        if stream_format is None:

            def split_unquoted(text: str, separator: str) -> list[str]:
                """Split ``text`` on ``separator`` outside double-quoted strings (RFC 9110 §5.6.4)."""
                parts: list[str] = []
                current: list[str] = []
                quoted = escaped = False
                for char in text:
                    if escaped:
                        escaped = False
                    elif quoted and char == "\\":
                        escaped = True
                    elif char == '"':
                        quoted = not quoted
                    elif char == separator and not quoted:
                        parts.append("".join(current))
                        current = []
                        continue
                    current.append(char)
                parts.append("".join(current))
                return parts

            accept = self.request.headers.get("Accept", "") or ""
            for media_range in split_unquoted(accept, ","):
                media_type, *params = (part.strip() for part in split_unquoted(media_range, ";"))
                if media_type.lower() != "text/event-stream":
                    continue
                quality = 1.0
                for param in params:
                    name, _, value = param.partition("=")
                    if name.strip().lower() == "q":
                        try:
                            quality = float(value.strip())
                        except ValueError:
                            quality = 0.0
                if quality > 0:  # NaN compares False, so it never selects SSE either
                    return "sse"
            return "chunked"

        if isinstance(stream_format, str):
            normalized = stream_format.strip().lower()
            if normalized in {"chunked", "sse"}:
                return normalized

        raise ValueError("Invalid stream_format: expected 'chunked' or 'sse'")

    def _get_output_mode(self, request: web.Request) -> OutputMode:
        """
        Determine output mode from request headers and parameters.

        Priority:
        1. Query parameter 'output_mode'
        2. Content-Type header
        3. Accept header
        4. Default to OutputMode.DEFAULT
        """
        # Check query parameters first
        qs = self.query_parameters(request)
        if "output_mode" in qs:
            mode = qs["output_mode"].lower()
            if mode in ["json", "html", "terminal", "markdown", "default"]:
                return OutputMode(mode if mode != "markdown" else "default")

        # Check Content-Type header
        content_type = request.headers.get("Content-Type", "").lower()
        if "application/json" in content_type:
            return OutputMode.JSON
        elif "text/html" in content_type:
            return OutputMode.HTML

        # Check Accept header
        accept = request.headers.get("Accept", "").lower()
        if "application/json" in accept:
            return OutputMode.JSON
        elif "text/html" in accept:
            return OutputMode.HTML
        elif "text/plain" in accept:
            return OutputMode.DEFAULT

        return OutputMode.DEFAULT

    def _format_to_output_mode(self, format_str: str) -> OutputMode:
        """
        Convert format string to OutputMode enum.

        Args:
            format_str: Format string (json, html, markdown, text, terminal)

        Returns:
            OutputMode enum value
        """
        format_map = {
            "json": OutputMode.JSON,
            "html": OutputMode.HTML,
            "markdown": OutputMode.DEFAULT,
            "text": OutputMode.DEFAULT,
            "terminal": OutputMode.TERMINAL,
            "default": OutputMode.DEFAULT,
        }
        return format_map.get(format_str.lower(), OutputMode.DEFAULT)

    def _prepare_response(self, ai_message: AIMessage, output_mode: OutputMode, format_kwargs: Dict[str, Any] = None):
        """
        Format and return the response based on output mode.

        Args:
            ai_message: The AIMessage response from the agent
            output_mode: The desired output format
            format_kwargs: Additional formatting options
        """
        formatter = OutputFormatter()

        if output_mode == OutputMode.JSON:
            usage = getattr(ai_message, "usage", None)
            response_data = {
                "content": ai_message.content,
                "metadata": {
                    "session_id": getattr(ai_message, "session_id", None),
                    "user_id": getattr(ai_message, "user_id", None),
                    "timestamp": getattr(ai_message, "timestamp", None),
                    "model": getattr(ai_message, "model", None),
                    "provider": getattr(ai_message, "provider", None),
                    "usage": usage.model_dump() if usage is not None else None,
                    "response_time": getattr(ai_message, "response_time", None),
                    "finish_reason": getattr(ai_message, "finish_reason", None),
                    "stop_reason": getattr(ai_message, "stop_reason", None),
                },
                "tool_calls": getattr(ai_message, "tool_calls", []),
                "sources": getattr(ai_message, "documents", []) if hasattr(ai_message, "documents") else [],
            }

            if hasattr(ai_message, "error") and ai_message.error:
                response_data["error"] = ai_message.error
                return self.json_response(response_data, status=400)

            return self.json_response(response_data)

        elif output_mode == OutputMode.HTML:
            # Return formatted HTML
            formatted_content = formatter.format(mode=output_mode, data=ai_message, **(format_kwargs or {}))

            # Create complete HTML page
            html_template = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Agent Response</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
            max-width: 900px;
            margin: 40px auto;
            padding: 20px;
            line-height: 1.6;
            background-color: #f5f5f5;
        }}
        .response-container {{
            background: white;
            padding: 30px;
            border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .metadata {{
            font-size: 0.9em;
            color: #666;
            margin-bottom: 20px;
            padding-bottom: 15px;
            border-bottom: 1px solid #eee;
        }}
        .content {{
            color: #333;
        }}
        .sources {{
            margin-top: 30px;
            padding-top: 20px;
            border-top: 1px solid #eee;
            font-size: 0.9em;
        }}
        code {{
            background: #f4f4f4;
            padding: 2px 6px;
            border-radius: 3px;
            font-family: 'Courier New', monospace;
        }}
        pre {{
            background: #f4f4f4;
            padding: 15px;
            border-radius: 5px;
            overflow-x: auto;
        }}
    </style>
</head>
<body>
    <div class="response-container">
        <div class="metadata">
            <strong>Agent Response</strong>
        </div>
        <div class="content">
            {formatted_content}
        </div>
    </div>
</body>
</html>
            """
            return web.Response(text=html_template, content_type="text/html", charset="utf-8")

        else:
            # Return markdown/plain text
            formatted_content = formatter.format(ai_message, **(format_kwargs or {}))
            return web.Response(text=str(formatted_content), content_type="text/plain", charset="utf-8")

    async def _add_session_mcp_servers(
        self,
        agent: AbstractBot,
        request_session: Any,
        tool_manager: Optional[ToolManager],
        mcp_configs: list,
    ) -> Optional[ToolManager]:
        """Connect requested MCP servers on the caller's session ToolManager only.

        The agent instance is shared between users, so it is never given a caller's servers.

        Args:
            agent: The shared agent instance.
            request_session: Session that owns the ToolManager.
            tool_manager: The session ToolManager, or ``None`` when there is none yet.
            mcp_configs: List of MCP server configurations.

        Returns:
            The session ToolManager holding the servers, or ``tool_manager`` when there is no session.
        """
        if request_session is None:
            self.logger.warning("No session: MCP servers for agent %s were not added", agent.name)
            return tool_manager
        if tool_manager is None:
            key = f"{agent_tooling_ref(agent)}_tool_manager"
            tool_manager = request_session.get(key)
            if tool_manager is None:
                tool_manager = agent.tool_manager.clone()
            request_session[key] = tool_manager
        await self._add_mcp_servers_to_tool_manager(tool_manager, mcp_configs)
        return tool_manager

    async def _add_mcp_servers_to_tool_manager(self, tool_manager: ToolManager, mcp_configs: list) -> None:
        """
        Add MCP servers directly to a ToolManager instance.

        Args:
            tool_manager: ToolManager instance to configure
            mcp_configs: List of MCP server configurations
        """
        for config_dict in mcp_configs:
            try:
                kwargs = dict(config_dict)
                public_only = kwargs.pop(PUBLIC_ONLY_ATTR, False)
                config = MCPServerConfig(**kwargs)
                if public_only:
                    setattr(config, PUBLIC_ONLY_ATTR, True)
                await session_mcp.connect_server(tool_manager, config)
            except Exception as exc:
                self.logger.warning("MCP connection failed: %s", type(exc).__name__)
                raise web.HTTPBadGateway(reason="MCP connection failed") from None

    async def _configure_tool_manager(
        self,
        data: Dict[str, Any],
        request_session: Any,
        agent_name: str = None,
        user_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> tuple[Union[ToolManager, None], List[Dict[str, Any]]]:
        """
        Configure a ToolManager from request payload or session.

        Delegates to UserObjectsHandler.configure_tool_manager().

        Args:
            data: Request body data (will be mutated)
            request_session: Session object for storing/retrieving ToolManager
            agent_name: Agent name used to namespace the session key

        Returns:
            Tuple of (ToolManager or None, remaining mcp_servers list)
        """
        return await self.user_objects_handler.configure_tool_manager(
            data, request_session, agent_name, user_id=user_id, agent_id=agent_id
        )

    async def _hydrate_cold_session(
        self, agent: AbstractBot, request_session: Any, user_id: Optional[str]
    ) -> Optional[ToolManager]:
        """Hydrate OAuth toolkits for a cold session (no ToolManager stored yet).

        Returns the hydrated ToolManager, or ``None`` when nothing was hydrated.
        Never overwrites an existing session ToolManager.
        """
        if request_session is None or not user_id:
            return None
        ref = agent_tooling_ref(agent)
        session_key = f"{ref}_tool_manager"
        if request_session.get(session_key) is not None:
            return None
        return await self.user_objects_handler._hydrate_oauth_toolkits(str(user_id), ref, session_key, request_session)

    def _check_methods(self, bot: AbstractBot, method_name: str):
        """Check if the method exists in the bot and is callable."""
        forbidden_methods = {
            "__init__",
            "__del__",
            "__getattribute__",
            "__setattr__",
            "configure",
            "_setup_database_tools",
            "save",
            "delete",
            "update",
            "insert",
            "__dict__",
            "__class__",
            "retrieval",
            "_define_prompt",
            "configure_llm",
            "configure_store",
            "default_tools",
            "session",
        }
        if not method_name:
            return None
        if method_name.startswith("_") or method_name in forbidden_methods or is_mcp_server_mutation(method_name):
            raise AttributeError(f"Method {method_name} error, not found or forbidden.")
        if not hasattr(bot, method_name):
            raise AttributeError(f"Method {method_name} error, not found or forbidden.")
        method = getattr(bot, method_name)
        if not callable(method):
            raise TypeError(f"Attribute {method_name} is not callable in bot {bot.name}.")
        return method

    @staticmethod
    def _sync_session_pandas(session_tool, dm):
        """Register the session DatasetManager's active frames into this request's REPL clone.

        Nothing on the shared agent is written: inside ``session_dataset_manager_scope`` the agent's
        ``dataframes``, ``df_metadata``, Prophet frames and prompt catalog read the bound session
        DatasetManager per call, so concurrent requests never see each other's catalog.
        """
        session_tool.register_dataframes(dm.get_active_dataframes(), alias_map=dm._get_alias_map())

    def _public_error_response(self, exc: BaseException) -> Optional[web.Response]:
        """Return ``self.json_response({"message", "code", "details"}, status=<found>.status)`` for the
        public error ``_public_error`` finds in ``exc`` (same precedence and ``details`` fallback), and
        log one WARNING without a traceback; None when there is none. Never raises. Never uses
        ``self.error`` (navigator maps 409/422/503 to a raised 400)."""
        try:
            payload = _public_error(exc)
            found = find_public_error(exc)
            if payload is None or found is None:
                return None
            self.logger.warning("AgentTalk: public error %s (%s)", payload["code"], type(exc).__name__)
            return self.json_response(
                {"message": payload["error"], "code": payload["code"], "details": payload["details"]},
                status=found.status,
            )
        except Exception:  # noqa: BLE001 - contract: never raises
            return None

    async def _execute_agent_method(
        self,
        bot: AbstractBot,
        method_name: str,
        data: Dict[str, Any],
        attachments: Dict[str, Any],
        use_background: bool,
    ) -> web.Response:
        """Resolve and invoke an agent method safely."""
        try:
            method = self._check_methods(bot, method_name)
        except (AttributeError, TypeError) as exc:
            self.logger.error("Method %s not available: %s", method_name, exc)
            return self.json_response(
                {"error": f"Method {method_name} not available."},
                status=400,
            )

        action = method_invocation_action(bot, method_name)
        if action != "agent:chat":
            agent_id = self.request.match_info.get("agent_id", "*")
            denied = await self._check_pbac_agent_access(agent_id=agent_id, action=action)
            if denied is not None:
                return denied

        sig = inspect.signature(method)
        method_params: Dict[str, Any] = {}
        missing_required: List[str] = []
        remaining_kwargs = dict(data)

        for param_name, param in sig.parameters.items():
            if param_name in ["self", "kwargs"]:
                continue

            if param.kind == inspect.Parameter.VAR_POSITIONAL:
                continue
            if param.kind == inspect.Parameter.VAR_KEYWORD:
                continue

            if param_name in remaining_kwargs:
                method_params[param_name] = remaining_kwargs.pop(param_name)
            elif param.default == inspect.Parameter.empty:
                missing_required.append(param_name)

            if param_name in attachments:
                method_params[param_name] = attachments[param_name]
                remaining_kwargs.pop(param_name, None)

        if missing_required:
            return self.json_response(
                {
                    "message": ("Required parameters missing: " f"{', '.join(missing_required)}"),
                    "required_params": [p for p in sig.parameters.keys() if p != "self"],
                },
                status=400,
            )

        final_kwargs = method_params | remaining_kwargs
        # Server-only kwargs (FEAT-975): body keys AND multipart attachment fields are stripped here.
        for server_only in (
            "authorized_identity",
            "persist_turn",
            "tenant",
            "tenant_id",
            "permission_context",
            "user_id",
        ):
            if server_only in final_kwargs:
                final_kwargs.pop(server_only)
                self.logger.warning("Ignoring client-supplied '%s' for method %s (FEAT-975)", server_only, method_name)
        try:
            if use_background:
                self._background_ready.set_result(
                    self.json_response({"message": "Request is being processed in the background."})
                )

            response = await method(**final_kwargs)
            if isinstance(response, web.Response):
                return response

            return self.json_response(
                {
                    "message": (f"Method {method_name} was executed successfully."),
                    "response": str(response),
                }
            )
        except Exception as exc:  # pylint: disable=broad-except
            public = self._public_error_response(exc)
            if public is not None:
                return public
            self.logger.error(
                f"Error calling method {method_name}: {exc}",
                exc_info=True,
            )
            return self.json_response(
                {"error": f"Error calling method {method_name}: {exc}"},
                status=500,
            )

    def _get_agent_name(self, data: dict) -> Union[str, None]:
        """
        Extract agent_name from request data or query string.

        Priority:
        1. Explicit 'agent_name' in request body
        2. 'agent_id' from URL path
        3. 'agent_name' in query string

        Args:
            data: Request body data

        Returns:
            agent_name or None
        """
        agent_name = self.request.match_info.get("agent_id", None)
        if not agent_name:
            agent_name = data.pop("agent_name", None)
        if not agent_name:
            qs = self.query_parameters(self.request)
            agent_name = qs.get("agent_name")
        return agent_name

    async def _notify_ws_channel(self, channel_id: str, message_id: Union[str, None], session_id: str):
        """Notify WebSocket channel that answer is ready."""
        try:
            ws_manager = self.request.app.get("user_socket_manager")
            if ws_manager:
                from datetime import datetime, timezone

                await ws_manager.notify_channel(
                    channel_id,
                    {
                        "type": "answer_ready",
                        "session_id": session_id,
                        "message_id": message_id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                )
        except Exception as e:
            self.logger.error("Error notifying WebSocket channel: %s", e)

    async def _caller_is_superuser(self) -> bool:
        """Tell whether the request scope marks the caller as a superuser.

        Uses the host-installed ``ScopeResolver`` (or the session default). Fails
        closed: any resolver error other than an HTTP denial means "not a superuser".

        Returns:
            ``True`` only when the resolved scope has ``is_superuser`` set to ``True``.

        Raises:
            web.HTTPException: Re-raised unchanged when the resolver denies the request.
        """
        try:
            scope = await get_scope_resolver(self.request.app).resolve(self.request)
        except web.HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed, never grant the override
            self.logger.debug("Unable to resolve request scope: %s", exc)
            return False
        return getattr(scope, "is_superuser", False) is True

    async def _get_user_session(self, data: dict) -> tuple[Union[str, None], Union[str, None]]:
        """
        Extract user_id and session_id from data or request context.

        Priority for session_id:
        1. Explicit 'session_id' in request body (conversation-specific)
        2. Generate new UUID (for new conversations)
        Note: We intentionally do NOT use browser session as it causes history mixing

        Priority for user_id (FEAT-954):
        1. ``request["user_id"]``, a server-side hook for host middleware.
        2. The authenticated identity, resolved backend-independently by
           ``parrot.auth.session_identity.resolve_user_id`` — ``request.user``
           (``Identity.id``) first, then the session's configured
           ``AUTH_USERID_ATTRIBUTE``, flat and nested. A flat session
           ``user_id`` is a BasicAuth-shaped convention, NOT a navigator-auth
           guarantee: each backend has its own ``userid_attribute`` (``id``
           on Azure, ``upn`` on ADFS, ``login`` on GitHub, ...), and nothing
           in navigator-auth ever sets ``request["user_id"]``.

        A ``user_id`` in the request body / query string is always removed from
        ``data``. One that differs from the identity above is honoured only for
        a superuser (see ``_caller_is_superuser``); otherwise it is ignored and
        a warning is logged, so a caller cannot act as another user.

        The returned ``user_id`` is always a ``str`` (or ``None``):
        ``Identity.id`` is typed ``Any`` and is an ``int`` primary key for
        DB-backed users, which callers key memory/permission contexts by.

        Args:
            data: Request body data

        Returns:
            Tuple of (user_id, session_id)
        """
        # ``request["user_id"]`` is not set by navigator-auth; it is kept as a
        # hook for host apps whose own middleware populates it.
        requested_user_id = data.pop("user_id", None)
        session_id = data.pop("session_id", None)
        request_session = None
        with contextlib.suppress(AttributeError):
            request_session = getattr(self.request, "session", None) or await get_session(self.request)
        user_id = self.request.get("user_id", None) or resolve_user_id(self.request, request_session)
        if requested_user_id not in (None, "") and str(requested_user_id) != str(user_id):
            # A client-chosen identity is an impersonation request: superusers only.
            if await self._caller_is_superuser():
                user_id = requested_user_id
            else:
                self.logger.warning("Ignoring client-supplied user_id for agent request")
        # Generate new session_id if not provided by client (never use browser session)
        if not session_id:
            session_id = uuid.uuid4().hex
        return (str(user_id) if user_id is not None else None), session_id

    async def _get_agent(self, data: Dict[str, Any]) -> Union[AbstractBot, web.Response]:
        """
        Get the agent instance from BotManager.

        Resolution order:
          1. Per-user bot — session cache (set by UserAgentHandler) or DB
             lookup via ``BotManager.get_user_bot``.
          2. System bot — registry / DB via ``BotManager.get_bot``.

        On success returns the bot instance.  The caller can detect a
        user-bot result by checking ``agent.chatbot_id`` against the
        session's ``BotManager.USER_BOTS_SESSION_KEY`` map (see
        :meth:`_resolve_bot`).
        """
        bot, _is_user = await self._resolve_bot(data)
        if isinstance(bot, web.Response):
            return bot
        if bot is None:
            agent_name = self._get_agent_name(data) or "<unknown>"
            return self.error(f"Agent '{agent_name}' not found.", status=404)
        return bot

    async def _resolve_bot(
        self,
        data: Dict[str, Any],
    ) -> Tuple[Optional[AbstractBot], bool]:
        """Resolve a bot, preferring user-defined bots, falling back to system bots.

        Returns ``(bot, is_user_bot)``.  ``bot`` may also be a ``web.Response``
        when an early-return error condition is hit (e.g. BotManager missing).
        """
        manager: BotManager = self.request.app.get("bot_manager")
        if not manager:
            return (
                self.json_response(
                    {"error": "BotManager is not installed."},
                    status=500,
                ),
                False,
            )

        agent_name = self._get_agent_name(data)
        if not agent_name:
            return self.error("Missing Agent Name", status=400), False

        # 1. Per-user bot — session cache or DB lookup.
        try:
            user_bot = await manager.get_user_bot(self.request, agent_name)
        except Exception:  # noqa: BLE001
            user_bot = None
        if user_bot is not None:
            return user_bot, True

        # 2. System bot.
        try:
            agent: AbstractBot = await manager.get_bot(agent_name)
        except Exception as exc:  # noqa: BLE001
            self.logger.error("Error retrieving agent %s: %s", agent_name, exc)
            return self.error(f"Error retrieving agent: {exc}", status=500), False
        return agent, False

    def _validate_dataset_context(
        self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
    ) -> Union[web.Response, DatasetContextRequest]:
        """Validate the dataset-context keys of a PATCH body without changing any state.

        Args:
            agent: Agent targeted by the request.
            data: PATCH body, mutated to remove dataset-context keys.
            request_session: Request-scoped session storage.

        Returns:
            The validated request, or an HTTP error response.
        """
        raw = {key: data.pop(key) for key in ("dataset_context", "query_slugs") if key in data}
        # A body that also configures tools may carry the keys the tool branch reads (session_id, ...).
        has_tool_keys = any(key in data for key in ("tools", "mcp_servers", "tool_config"))
        unknown = [] if has_tool_keys else sorted(str(key) for key in data)
        if unknown:
            return self.json_response(
                {"error": "Invalid dataset context request", "detail": f"Unknown keys: {', '.join(unknown)}"},
                status=400,
            )
        try:
            request_body = DatasetContextRequest(**raw)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            return self.json_response({"error": "Invalid dataset context request", "detail": errors}, status=400)

        from ..bots.data import PandasAgent

        if not isinstance(agent, PandasAgent):
            return self.error(
                f"Agent '{agent.name}' has no DatasetManager; dataset contexts need a PandasAgent.", status=400
            )
        if request_session is None:
            return self.error("A user session is required to configure a dataset context.", status=400)

        requested = request_body.dataset_context
        declared = getattr(getattr(agent, "_dataset_manager", None), "contexts", None) or {}
        if requested is not None and requested not in declared:
            return self.error(f"Agent '{agent.name}' declares no dataset context '{requested}'.", status=404)
        return request_body

    def _refuse_dataset_request(self, agent: AbstractBot, exc: Exception) -> web.Response:
        """Return the 503 answer for a dataset policy that could not be applied."""
        self.logger.error("Refusing dataset request for agent '%s': %s", agent.name, exc)
        return self.json_response({"error": POLICY_ERROR_MESSAGE}, status=503)

    async def _setup_dataset_context(
        self, agent: AbstractBot, request_body: DatasetContextRequest, request_session: Any
    ) -> Union[web.Response, Dict[str, Any]]:
        """Activate a dataset context and add query slugs from a validated PATCH body.

        Args:
            agent: Agent whose session dataset manager will be configured.
            request_body: Request validated by :meth:`_validate_dataset_context`.
            request_session: Request-scoped session storage.

        Returns:
            A context summary or an HTTP error response.
        """
        handler = self.user_objects_handler
        previous = handler.get_active_dataset_context(request_session, agent.name)
        if request_body.clears_context:
            context = None
        elif request_body.dataset_context is not None:
            context = request_body.dataset_context
        else:
            declared = getattr(getattr(agent, "_dataset_manager", None), "contexts", None) or {}
            context = previous if previous in declared else None

        try:
            dataset_manager = await handler.configure_dataset_manager(
                request_session, agent, agent_name=agent.name, context=context, request=self.request
            )
            # Before any change: a policy that cannot be evaluated must leave the session as it was.
            await self._filter_datasets_for_user(dataset_manager)
        except UnknownDatasetContextError as exc:
            return self.error(str(exc), status=404)
        except DatasetPolicyError as exc:
            return self._refuse_dataset_request(agent, exc)

        pointer = previous
        if request_body.clears_context or request_body.dataset_context is not None or context != previous:
            pointer = context
            handler.set_active_dataset_context(request_session, agent.name, pointer)
        added, skipped = handler.add_query_slugs(
            dataset_manager,
            request_body.query_slugs,
            request_session=request_session,
            agent_name=agent.name,
            context=context,
        )
        try:
            denied = set(await self._filter_datasets_for_user(dataset_manager)) if added else set()
        except DatasetPolicyError as exc:
            for name in added:
                dataset_manager.remove(name)
                handler.forget_query_slug(request_session, agent.name, context, name)
            if pointer != previous:
                handler.set_active_dataset_context(request_session, agent.name, previous)
            return self._refuse_dataset_request(agent, exc)
        skipped += [name for name in added if name in denied]
        added = [name for name in added if name not in denied]
        self.logger.info(
            "Dataset context '%s' active for agent '%s' (%d added slugs).", context, agent.name, len(added)
        )
        return {
            "agent": agent.name,
            "dataset_context": context,
            "datasets": list(dataset_manager._datasets),
            "added_query_slugs": added,
            "skipped_query_slugs": skipped,
            "message": "Dataset context saved to session.",
        }

    async def _resolve_dataset_context(
        self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
    ) -> Optional[str]:
        """Pop and resolve a POST dataset context against the agent's declarations.

        Args:
            agent: Agent receiving the turn.
            data: POST body, mutated to remove ``dataset_context``.
            request_session: Request-scoped session storage.

        Raises:
            ValueError: The explicit context has an invalid name.
            UnknownDatasetContextError: The explicit context is not declared by the agent.

        Returns:
            The effective context name, or ``None`` for the default catalog.
        """
        requested = data.pop("dataset_context", None)
        from ..bots.data import PandasAgent

        if not isinstance(agent, PandasAgent):
            return None

        declared = getattr(getattr(agent, "_dataset_manager", None), "contexts", None) or {}
        if requested is not None:
            if not isinstance(requested, str) or re.fullmatch(CONTEXT_NAME_PATTERN, requested) is None:
                raise ValueError("Invalid dataset context.")
            if requested not in declared:
                raise UnknownDatasetContextError(f"Agent '{agent.name}' declares no dataset context '{requested}'.")
            return requested

        if not declared:
            return None

        active = self.user_objects_handler.get_active_dataset_context(request_session, agent.name)
        if active is not None and active not in declared:
            self.user_objects_handler.set_active_dataset_context(request_session, agent.name, None)
            self.logger.info("Cleared stale dataset context '%s' for agent '%s'.", active, agent.name)
            return None
        return active

    async def _suspended_dataset_context(
        self,
        agent: AbstractBot,
        hitl_response: Any,
        fallback: Optional[str],
        *,
        tenant_id: str,
        user_id: Optional[str],
        session_id: Optional[str],
    ) -> Optional[str]:
        """Return the dataset context of the suspended turn a resume answers.

        Args:
            agent: Agent receiving the resume.
            hitl_response: The ``hitl_response`` body; its ``turn_id`` is the interaction id.
            fallback: Context to use when no matching suspension is found.
            tenant_id: Tenant from the authorized turn.
            user_id: Authenticated user.
            session_id: Conversation to resume.

        Returns:
            The recorded context, or ``None`` for the default catalog.
        """
        declared = getattr(getattr(agent, "_dataset_manager", None), "contexts", None)
        interaction_id = hitl_response.get("turn_id") if isinstance(hitl_response, dict) else None
        if not isinstance(declared, dict) or not declared or not interaction_id:
            return fallback
        try:
            from parrot.human import get_default_human_manager  # noqa: PLC0415
            from parrot.human.suspended_store import SuspendedExecutionStore  # noqa: PLC0415

            manager = get_default_human_manager()
            if manager is None:
                return fallback
            suspended = await SuspendedExecutionStore(await manager._get_redis()).load(str(interaction_id))
        except Exception as exc:  # noqa: BLE001 - the resume itself reports an unreachable store.
            self.logger.warning("Could not read the dataset context of interaction %s: %s", interaction_id, exc)
            return fallback
        if suspended is None or not suspended.matches_turn(
            interaction_id=str(interaction_id),
            bot_name=agent.name,
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=session_id,
        ):
            return fallback
        return suspended.dataset_context if suspended.dataset_context in declared else None

    async def _bind_session_datasets(
        self,
        agent: AbstractBot,
        request_session: Any,
        dataset_context: Optional[str],
        turn_scope: contextlib.AsyncExitStack,
        *,
        evict_tables: bool = True,
        repl_key: Optional[Any] = None,
        permission_context: Optional["PermissionContext"] = None,
    ) -> None:
        """Bind this request's session datasets and REPL to a PandasAgent until ``turn_scope`` closes.

        Does nothing for other agents. The caller holds the agent's HTTP request lock.

        Args:
            agent: Agent receiving the turn.
            request_session: Request-scoped session storage.
            dataset_context: Effective dataset context, or ``None`` for the default catalog.
            turn_scope: Async exit stack that unbinds the catalog, restores the REPL tool and closes its clone.
            evict_tables: Drop table frames left by the previous turn; ``False`` when resuming a turn.
            repl_key: Trusted server-side identity for an agent-scoped REPL lease.
            permission_context: Effective permissions used to derive the access revision.
        """
        # Import PandasAgent here to avoid circular imports
        from ..bots.data import PandasAgent

        if not isinstance(agent, PandasAgent):
            return
        user_dataset_manager = await self.user_objects_handler.configure_dataset_manager(
            request_session,
            agent,
            agent_name=agent.name,
            context=dataset_context,
            request=getattr(self, "request", None),
        )
        if user_dataset_manager:
            # PBAC dataset filtering — remove denied datasets before agent receives them
            await self._filter_datasets_for_user(user_dataset_manager)
            # Bind the session DatasetManager to this request only. Attaching it to the shared agent
            # let a concurrent request read it, or restore the agent's own over it mid-turn.
            turn_scope.enter_context(agent.session_dataset_manager_scope(user_dataset_manager))
            # Its callbacks still target the previous turn's discarded REPL clone; silence them for the
            # eviction below. This request's callbacks are wired once its clone exists.
            user_dataset_manager.set_on_change(_ignore_dataset_change)
            # Evict table source DataFrames from the previous turn.
            # Table sources hold query-specific data (columns/filters vary
            # per SQL) so the LLM must call fetch_dataset again with a
            # fresh SQL appropriate to the new question.
            evicted = user_dataset_manager.evict_table_sources() if evict_tables else 0
            self.logger.debug(
                "Bound session DatasetManager to this request on agent '%s' "
                "(%d datasets, evicted %d stale table sources).",
                agent.name,
                len(user_dataset_manager.list_dataframes()),
                evicted,
            )

        # Create session-isolated PythonPandasTool so concurrent requests
        # don't share/overwrite each other's DataFrames in locals/globals.
        session_pandas_tool = None
        original_pandas_tool = agent._get_python_pandas_tool()
        if original_pandas_tool:
            dm = user_dataset_manager or getattr(agent, "_dataset_manager", None)
            from parrot.tools.pythonpandas import ReplTurn  # noqa: PLC0415 - same lazy pattern as PandasAgent above

            # The turn owns its clone: turn_scope closes it and clears only the hooks installed below.
            turn = ReplTurn(original_pandas_tool, dm)
            session_pandas_tool = await turn_scope.enter_async_context(turn)
            request = getattr(self, "request", None)
            registry = getattr(request, "app", {}).get("repl_pool_registry")
            if registry is not None and repl_key is not None and getattr(agent, "_repl_pool_scope", None) == "agent":
                revision = _repl_access_revision(permission_context, dataset_context, user_dataset_manager)
                if (
                    revision is not None
                    and session_pandas_tool.execution_mode == "worker"
                    and registry._accepts(
                        repl_key.agent,
                        agent._repl_worker_config,
                        getattr(original_pandas_tool, "_worker_repl_kwargs", None),
                    )
                ):
                    self._schedule_repl_expiry(registry, repl_key, request_session)
                    ticket = getattr(self, "_repl_ticket", None)
                    session_pandas_tool._repl_lease_provider = lambda: registry.lease(repl_key, revision, ticket)
            # Bound to this request only; turn_scope unbinds it. The shared registry is never written.
            turn_scope.enter_context(agent.session_data_tool_scope(session_pandas_tool))
            if not getattr(agent, "_dataset_router_enabled", False):
                # Router-enabled agents (FEAT-931) hand the clone to the model per request. Other agents
                # have the shared tool registered, so serve its calls from the clone in this context.
                turn_scope.enter_context(original_pandas_tool.redirect_to(session_pandas_tool))
            # Point the sync callback and repl_locals at the session tool
            if dm:
                turn._install_hooks(lambda: self._sync_session_pandas(session_pandas_tool, dm))
            self.logger.debug(
                "Created session-isolated PythonPandasTool for agent '%s'.",
                agent.name,
            )
        if user_dataset_manager:
            # Load this session's frames into the request's REPL clone. dataframes, df_metadata, Prophet and
            # the prompt catalog already read the bound session DatasetManager; the shared agent is untouched.
            if session_pandas_tool is not None:
                self._sync_session_pandas(session_pandas_tool, user_dataset_manager)
            else:
                # No REPL: re-point the DatasetManager's callbacks away from the previous turn's clone.
                user_dataset_manager.set_on_change(agent._sync_dataframes_from_dm)
                user_dataset_manager.set_repl_locals_getter(agent._get_repl_locals)

    @staticmethod
    def _schedule_repl_expiry(registry: Any, repl_key: Any, request_session: Any) -> None:
        """Invalidate shared REPL workers when the session says it expires; silent expiry stays with the idle TTL."""
        created = getattr(request_session, "created", None)
        max_age = getattr(request_session, "max_age", None)
        if isinstance(created, (int, float)) and isinstance(max_age, (int, float)) and max_age > 0:
            registry.schedule_expiry(repl_key, created + max_age)

    async def _mcp_scope(self, session: Any, agent: AbstractBot, user_id: str | None) -> tuple[str, str | None]:
        """Resolve the caller without the unrelated global skill-view fallback on tenant failure."""
        try:
            scope = await get_scope_resolver(self.request.app).resolve(self.request)
        except web.HTTPException:
            raise
        except Exception:
            raise web.HTTPServiceUnavailable(reason="MCP scope is unavailable") from None
        key = session_mcp.session_mcp_key(session, agent, user_id, scope.tenant)
        if not key or user_id != resolve_user_id(self.request, session) or user_id != scope.user_id:
            raise web.HTTPUnauthorized(reason="An authenticated session is required")
        return key, scope.tenant

    async def _authorized_mcp_servers(
        self,
        agent: AbstractBot,
        servers: list[session_mcp.SessionServer],
        tenant: str | None,
        user_id: str,
        *,
        writing: bool = False,
    ) -> list[dict[str, Any]]:
        """Check PBAC before resolving any host configuration, including on cold sessions."""
        allowed = await self._filter_mcp_servers_for_user(servers)
        inherited = session_mcp.inherited_names(getattr(agent, "tool_manager", None))
        allowed = [server for server in allowed if server.name not in inherited]
        configs = session_mcp.resolve_servers(allowed, self.request.app, tenant, user_id, writing=writing)
        if configs:
            configs = await session_mcp.guard_session_destinations(configs, allowed, self.request.app, tenant)
        if writing and len(configs) != len(servers):
            raise web.HTTPForbidden(reason="MCP configuration is not permitted")
        return configs

    async def _shadow_refused_session_servers(
        self,
        manager: ToolManager,
        owner: ToolManager,
        shared: Optional[ToolManager],
        tenant: str | None,
        user_id: Optional[str],
    ) -> None:
        """Hide from this turn the session-owned servers this tenant did not activate or policy refuses.

        Args:
            manager: The turn's clone, which loses the refused proxies.
            owner: The session manager that owns the clients; it is not modified.
            shared: The agent's manager, whose proxies are left alone.
            tenant: Tenant authorized for this request, or ``None`` for a global session.
            user_id: The authenticated owner, or ``None`` to hide every session-owned server.
        """
        names = owner.list_mcp_servers()
        if not names:
            return
        permitted: set[str] = set()
        if user_id:
            configs = [owner.get_mcp_config(name) for name in names]
            for config in await self._filter_mcp_servers_for_user(configs):
                if session_mcp.activator_tenant(config) != tenant:
                    continue
                if session_mcp.resolve_preference(config, self.request.app, tenant, user_id) is not None:
                    permitted.add(config.name)
        session_mcp.shadow_servers(manager, shared, set(names) - permitted)

    async def _visible_tool_names(
        self, manager: ToolManager, owner: Any, agent: AbstractBot, user_id: Optional[str]
    ) -> list[str]:
        """Name *manager*'s tools, leaving out session-owned MCP tools a chat turn would hide.

        Args:
            manager: The configured manager; it is not modified.
            owner: The stored session manager that owns the clients, if any.
            agent: The shared agent.
            user_id: The authenticated caller.
        """
        if not isinstance(owner, ToolManager) or not owner.list_mcp_servers():
            return list(manager.list_tools())
        try:
            scope = await get_scope_resolver(self.request.app).resolve(self.request)
        except web.HTTPException:
            raise
        except Exception:  # noqa: BLE001 - an unresolved caller sees no session-owned server
            scope = None
        permitted = owner.clone()
        await self._shadow_refused_session_servers(
            permitted,
            owner,
            agent.tool_manager,
            scope.tenant if scope else None,
            user_id if scope and user_id == scope.user_id else None,
        )
        shown = set(permitted.list_tools())
        # Matched by instance: a same-name descriptor connected for this request stays listed.
        hidden = {id(owner.get_tool(name)) for name in owner.list_tools() if name not in shown}
        return [name for name in manager.list_tools() if id(manager.get_tool(name)) not in hidden]

    async def _request_mcp_tools(
        self,
        stack: contextlib.AsyncExitStack,
        agent: AbstractBot,
        request_session: Any,
        base: ToolManager | None,
        configs: list[dict[str, Any]],
        tenant: str | None,
        descriptors: list[session_mcp.SessionServer],
    ) -> ToolManager:
        """Attach authorized servers to an isolated manager and release only this request's clients."""
        manager = (
            session_mcp.session_manager(base, getattr(agent, "tool_manager", None), clone=True)
            if base is not None
            else agent.tool_manager.clone()
        )
        stack.push_async_callback(manager.disconnect_all_mcp)
        # A session descriptor takes precedence over a same-name server the session already holds.
        session_mcp.shadow_servers(manager, getattr(agent, "tool_manager", None), {entry.name for entry in descriptors})
        if configs:
            await self._add_session_mcp_servers(agent, request_session, manager, configs)
        if getattr(agent, "enable_mcp_restore", False):
            # A denied descriptor must still shadow a saved preference of the same name.
            reserved = session_mcp.inherited_names(getattr(agent, "tool_manager", None))
            reserved.update(entry.name for entry in descriptors)
            # A live session-owned server is not reconnected, even when it contributes no tools.
            ref = agent_tooling_ref(agent)
            owner = request_session.get(f"{ref}_tool_manager") if request_session is not None else None
            if isinstance(owner, ToolManager):
                reserved.update(owner.list_mcp_servers())
            scope = {"tenant": tenant, "reserved_names": reserved}
            await self._restore_user_mcp_servers(
                tool_manager=manager,
                request_session=request_session,
                agent_name=agent.name,
                **(scope if reserved or tenant is not None else {}),
            )
        return manager

    async def _setup_agent_tools(
        self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
    ) -> Union[web.Response, ToolManager, None]:
        """Validate PATCH on a private manager before committing its data-only session configuration."""
        ref = agent_tooling_ref(agent)
        user_id, _ = await self._get_user_session(data)
        try:
            updates = session_mcp.requested_servers(data)
        except ValueError as exc:
            return self.error(str(exc), status=400)

        manager_key = f"{ref}_tool_manager"
        config_key = f"{ref}_tool_config"
        marker_key = f"{ref}_toolkit_overrides_rev"
        target = request_session
        if updates is not None or getattr(agent, "enable_mcp_restore", False):
            key, tenant = await self._mcp_scope(request_session, agent, user_id)
        if updates is not None:
            configs = await self._authorized_mcp_servers(agent, updates, tenant, user_id, writing=True)
            # Stage ordinary tools and overrides too. A failed connection or CAS must leave
            # the previous manager, marker and configuration untouched.
            staged_keys = (key, manager_key, config_key, marker_key)
            target = SessionData(data={"user_id": user_id})
            target.update({k: request_session[k] for k in staged_keys if k in request_session})
            if manager_key in target:
                target[manager_key] = session_mcp.session_manager(target[manager_key], agent.tool_manager, clone=True)
            if isinstance(target.get(config_key), dict):
                target[config_key] = {k: v for k, v in target[config_key].items() if k != "mcp_servers"}
            session_mcp.write_servers(target, key, updates)
            data = dict(data)
            # A purely nested MCP update must not create an empty ordinary manager
            # that shadows the agent's built-in tools.
            if isinstance(data.get("tool_config"), dict) and set(data["tool_config"]) == {"mcp_servers"}:
                data.pop("tool_config")

        try:
            await self._hydrate_cold_session(agent, target, user_id)
            # An ordinary PATCH extends the stored manager in place: keep its state to restore on failure.
            stored = target.get(manager_key) if target is request_session and target is not None else None
            snapshot = stored.clone() if isinstance(stored, ToolManager) else None
            base, _ = await self._configure_tool_manager(data, target, agent_name=ref, user_id=user_id, agent_id=ref)
        except ValueError as exc:
            return self.error(str(exc), status=400)

        try:
            base = await self._apply_user_toolkit_overrides(agent, target, base)
            async with contextlib.AsyncExitStack() as stack:
                manager = base
                if updates is not None or (getattr(agent, "enable_mcp_restore", False) and base is not None):
                    manager = await self._request_mcp_tools(
                        stack,
                        agent,
                        request_session,
                        base,
                        configs if updates is not None else [],
                        tenant,
                        session_mcp.read_servers(target, key),
                    )
                await self._restrict_configured_tools(manager)
                if manager is not None:
                    owner = request_session.get(manager_key) if request_session is not None else None
                    self._configured_tool_names = await self._visible_tool_names(manager, owner, agent, user_id)
            if updates is not None:
                # PATCH owns the commit so mixed requests cannot write before dataset authorization.
                self._pending_mcp_changes = {k: target[k] for k in staged_keys if k in target}
            elif manager is not base and request_session is not None:
                await session_mcp.adopt_clients(request_session.get(manager_key), manager)
                request_session[manager_key] = manager
            return manager
        except BaseException:
            if target is request_session and request_session is not None:
                request_session.pop(manager_key, None)
                request_session.pop(marker_key, None)
                if snapshot is not None:
                    # Drop the partial configuration, not the earlier tools or the session's connections.
                    request_session[manager_key] = snapshot
                    await session_mcp.adopt_clients(stored, snapshot)
            raise

    async def _apply_user_toolkit_overrides(
        self, agent: AbstractBot, request_session: Any, tool_manager: Optional[ToolManager]
    ) -> Optional[ToolManager]:
        """Build the effective session ToolManager with the user's toolkit overrides (FEAT-593).

        Always on (no opt-in flag). Returns ``tool_manager`` unchanged when the user has no
        overrides or the stored revision marker is current. Never raises.
        """
        user_id = None
        for attr in ("user_id", "id", "username"):
            if hasattr(request_session, attr):
                user_id = getattr(request_session, attr)
                break
        if not user_id or request_session is None:
            return tool_manager
        svc = ToolkitConfigService()
        try:
            ref = agent_tooling_ref(agent)
            overrides = await svc.load(str(user_id), ref)
            if not overrides:
                return tool_manager
            marker_key = f"{ref}_toolkit_overrides_rev"
            marker = f"{getattr(agent, '_tooling_revision', '')}:{await svc.revision(str(user_id), ref)}"
            if tool_manager is not None and request_session.get(marker_key) == marker:
                return tool_manager
            base = tool_manager if tool_manager is not None else agent.tool_manager.clone()
            bot_policy = getattr(agent.tool_manager, "execution_policy", None)
            defaults = {spec.slug: spec for spec in (getattr(agent, "_pending_toolkit_specs", None) or [])}
            file_backed = bool(getattr(agent, "_agent_datasets_contributed", False))
            dataset_cls = agent._resolve_spec_class("dataset_manager") if file_backed else None
            session_dm = getattr(agent, "_dataset_manager", None)
            for override in overrides:
                default_spec = defaults.get(override.slug)
                if default_spec is None:
                    continue
                if file_backed and dataset_cls is not None and override.slug.lower() == "dataset_manager":
                    # FEAT-1033: a file-backed build never hydrates a generic DatasetManager override;
                    # the saved record stays dormant and the authorized tools are restored below.
                    continue
                allowed = set(default_spec.user_overridable)
                params = await hydrate_params(default_spec)
                params.update({key: value for key, value in override.params.items() if key in allowed})
                for key, vault_ref in override.secret_refs.items():
                    if key in allowed:
                        params[key] = (await retrieve_vault_credential(str(user_id), vault_ref))[key]
                cls = agent._resolve_spec_class(override.slug)
                for tool_name in base.list_tools():
                    if isinstance(get_toolkit_owner(base.get_tool(tool_name)), cls):
                        base.remove_tool(tool_name)
                signature = inspect.signature(cls.__init__).parameters
                accepted = {
                    name
                    for name, parameter in signature.items()
                    if name != "self" and parameter.kind is not inspect.Parameter.VAR_KEYWORD
                }
                filtered = {name: value for name, value in params.items() if name in accepted}
                # PA-9: a user override is a construction path too: through the agent's bound host parameter hook
                toolkit = base.build_toolkit(cls, override.slug, filtered)
                base.register_toolkit(toolkit)
                if base.execution_policy is None and bot_policy is not None:
                    # FEAT-933: an existing session manager (PATCH tool configuration, OAuth hydration) has no
                    # policy of its own; give the override's tools the bot's route as their fallback, which a
                    # dispatch through that manager uses, so the override follows the bot's sandbox rules.
                    for tool_name in base.list_tools():
                        tool = base.get_tool(tool_name)
                        if get_toolkit_owner(tool) is toolkit:
                            bot_policy.apply_to_tool(tool)
            if file_backed and dataset_cls is not None:
                # FEAT-1033: on a changed revision drop only the previous generic DatasetManager override
                # owner, then restore the authorized tools from the session catalog (or the bot's manager).
                authorized = session_dm if isinstance(session_dm, dataset_cls) else None
                if authorized is None:
                    candidate = getattr(agent.tool_manager, "_dataset_manager", None)
                    authorized = candidate if isinstance(candidate, dataset_cls) else None
                stale_owners = set()
                for tool_name in base.list_tools():
                    owner = get_toolkit_owner(base.get_tool(tool_name))
                    if isinstance(owner, dataset_cls) and owner is not authorized:
                        stale_owners.add(owner)
                for owner in stale_owners:
                    for tool_name in base.list_tools():
                        if get_toolkit_owner(base.get_tool(tool_name)) is owner:
                            base.remove_tool(tool_name)
                if authorized is not None:
                    present = {get_toolkit_owner(base.get_tool(tool_name)) for tool_name in base.list_tools()}
                    if authorized not in present:
                        base.register_toolkit(authorized)
            request_session[f"{ref}_tool_manager"] = base
            request_session[marker_key] = marker
            return base
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Toolkit override application failed for '%s': %s", agent.name, type(exc).__name__)
            return tool_manager

    async def _restore_user_mcp_servers(
        self,
        tool_manager: Any,
        request_session: Any,
        agent_name: str,
        *,
        tenant: str | None = None,
        reserved_names: set[str] | None = None,
    ) -> None:
        """Restore previously-saved MCP server configurations from persistence.

        Runs during :meth:`_setup_agent_tools` for agents that opt in by setting
        ``enable_mcp_restore = True``.  For each saved :class:`UserMCPServerConfig`:

        1. Retrieves the Vault credential (if any) through the configured Vault store.
        2. Calls the appropriate ``create_*`` factory function.
        3. Registers the resulting config on the session ToolManager.

        Failures are logged as ``WARNING`` and do **not** abort the PATCH — the
        restore is best-effort.  If ``tool_manager`` is ``None`` or the user ID
        cannot be extracted, the method is a no-op.

        Args:
            tool_manager: Session-scoped ToolManager to register tools on.
                If ``None``, the method returns immediately.
            request_session: The authenticated session object.  Used to extract
                the ``user_id``.
            agent_name: Agent name used as the session key prefix (also the
                ``agent_id`` for persisted configs).
            tenant: Server-resolved tenant whose current policy governs the factory destination.
            reserved_names: Session descriptor names, including those now denied by policy.
        """
        if tool_manager is None:
            return

        # Navigator's storage identity is not necessarily the authenticated subject.
        if isinstance(request_session, SessionData):
            user_id = resolve_user_id(self.request, request_session)
        else:
            user_id = next(
                (
                    getattr(request_session, attr)
                    for attr in ("user_id", "id", "username")
                    if hasattr(request_session, attr)
                ),
                None,
            )

        if not user_id:
            self.logger.debug(
                "MCP restore skipped: no user_id on request_session",
            )
            return

        user_id = str(user_id)

        # Load saved configs from DocumentDB
        persistence = _MCPPersistenceService()
        try:
            saved_configs = await persistence.load_user_mcp_configs(
                user_id=user_id,
                agent_id=agent_name,
            )
        except Exception as exc:
            self.logger.warning(
                "MCP restore: failed to load configs for user='%s' agent='%s': %s",
                user_id,
                agent_name,
                type(exc).__name__,
            )
            return

        if not saved_configs:
            return

        # Denied servers are dropped before their Vault secrets are read or a connection is made.
        allowed_servers = await self._filter_mcp_servers_for_user(
            [{"name": config.server_name} for config in saved_configs]
        )
        allowed_names = {server["name"] for server in allowed_servers}
        occupied = set(reserved_names or ())
        if isinstance(tool_manager, ToolManager):
            occupied.update(session_mcp.inherited_names(tool_manager))
        allowed_names.difference_update(occupied)
        saved_configs = [config for config in saved_configs if config.server_name in allowed_names]
        if not saved_configs:
            return

        _restore_factory_map = _get_factory_map()

        # Load the vault key ring once for all secrets retrieval
        try:
            from parrot.security.vault_utils import get_vault_keyring

            get_vault_keyring()
        except Exception as exc:
            self.logger.warning("MCP restore: vault unavailable, skipping restore: %s", type(exc).__name__)
            return

        for config in saved_configs:
            try:
                factory_fn = _restore_factory_map.get(config.server_name)
                if factory_fn is None:
                    self.logger.debug(
                        "MCP restore: no factory for server '%s', skipping",
                        config.server_name,
                    )
                    continue

                # Retrieve and decrypt secrets from Vault if needed
                secret_params: Dict[str, Any] = {}
                if config.vault_credential_name:
                    try:
                        secret_params = await retrieve_vault_credential(user_id, config.vault_credential_name)
                    except KeyError:
                        self.logger.warning(
                            "MCP restore: Vault credential '%s' missing " "for server '%s', skipping",
                            config.vault_credential_name,
                            config.server_name,
                        )
                        continue
                    except Exception as exc:
                        self.logger.warning(
                            "MCP restore: failed to decrypt Vault credential " "'%s' for server '%s': %s",
                            config.vault_credential_name,
                            config.server_name,
                            type(exc).__name__,
                        )
                        continue

                # Build MCP config and register on ToolManager
                saved_params = {**config.params, **secret_params}
                factory_kwargs = session_mcp.declared_params(config.server_name, saved_params)
                if dropped := sorted(set(saved_params) - set(factory_kwargs)):
                    # Connecting without a saved tool restriction would grant more than the record allows.
                    restricted = {"allowed_tools", "blocked_tools", "require_confirmation"}.intersection(dropped)
                    self.logger.warning(
                        "MCP restore: unsupported parameters %s of '%s'%s",
                        dropped,
                        config.server_name,
                        ", skipping" if restricted else " ignored",
                    )
                    if restricted:
                        continue
                if not session_mcp.valid_account_id(config.server_name, factory_kwargs):
                    self.logger.warning("MCP restore: destination of '%s' refused, skipping", config.server_name)
                    continue
                candidate = factory_fn(**factory_kwargs)
                # Factories may accept aliases. The registry slug grants no permission
                # to connect to a different or already occupied server name.
                if candidate.name in occupied:
                    continue
                if candidate.name != config.server_name and not await self._filter_mcp_servers_for_user([candidate]):
                    continue
                mcp_config = session_mcp.resolve_preference(candidate, self.request.app, tenant, user_id)
                if mcp_config is None:
                    continue
                # Operator-registered servers replace the candidate and are exempt.
                if mcp_config is candidate and not await session_mcp.admit_destination(
                    config.server_name, factory_kwargs, candidate
                ):
                    self.logger.warning("MCP restore: destination of '%s' refused, skipping", config.server_name)
                    continue
                tools = await session_mcp.connect_server(tool_manager, mcp_config)
                occupied.add(mcp_config.name)
                self.logger.info(
                    "MCP restore: restored '%s' with %d tool(s) for user='%s'",
                    config.server_name,
                    len(tools),
                    user_id,
                )

            except Exception as exc:
                self.logger.warning(
                    "MCP restore: failed to restore server '%s' for user='%s': %s",
                    config.server_name,
                    user_id,
                    type(exc).__name__,
                )
                # Continue with remaining servers — never fail the PATCH

    async def _persist_attachments(self, bot: AbstractBot, attachments: Dict[str, Any]) -> Dict[str, Any]:
        """Persist uploads before the request branches on a query.

        This runs inside ``agent.session(...)`` so ``handle_files`` can use the
        request-bound session. Persistence failures are reported to upload-only
        callers but must not prevent a chat prompt from running.
        """
        empty = {"dataframes": [], "files": [], "errors": []}
        if not attachments:
            return empty
        try:
            return await bot.handle_files(attachments)
        except Exception as exc:  # noqa: BLE001 -- chat must survive upload persistence failures
            self.logger.error("Attachment persistence failed: %s", exc, exc_info=True)
            return {**empty, "errors": [{"filename": "*", "error": str(exc)}]}

    async def _handle_attachments(self, agent: AbstractBot, upload_result: Dict[str, Any]) -> web.Response:
        """Return the upload-only result without claiming discarded files succeeded."""
        result = {
            "files": upload_result.get("files", []),
            "dataframes": upload_result.get("dataframes", []),
            "errors": upload_result.get("errors", []),
            "agent": agent.name,
        }
        if result["files"] or result["dataframes"]:
            return self.json_response(result)
        if result["errors"]:
            return self.json_response(result, status=400)
        return self.json_response({"error": "query is required"}, status=400)

    async def _handle_hitl_resume(
        self,
        hitl_response: dict,
        agent: Any,
        session_id: Optional[str],
        user_id: Optional[str],
        request_session: Any,
    ) -> web.Response:
        """Handle a HITL resume request (FEAT-204).

        Called when ``AgentTalk.post`` detects a ``hitl_response`` tag in the
        request body.  Validates the respondent, performs the three-state
        TTL/tombstone check, routes the answer through the manager, loads the
        suspended tool-loop state, and calls ``agent.resume()`` to continue
        the agent run to a final ``success`` response.

        Args:
            hitl_response: The ``hitl_response`` body dict with keys
                ``turn_id`` (interaction_id), ``value``, and optionally
                ``response_type``.
            agent: The resolved ``AbstractBot`` for this request.
            session_id: The user's session identifier.
            user_id: The authenticated user ID.
            request_session: The request session object (for respondent lookup).

        Returns:
            An HTTP 200 JSON response — either the resumed ``success`` reply
            or an informational ``expired``/``already_answered`` envelope.
        """
        # Re-evaluate the resolved agent before reading or consuming a pending reply.
        try:
            current = await authorize_protected_action(self.request, action="agent:chat", resource_name=agent.name)
        except web.HTTPException as error:
            status = error.status if error.status in (401, 503) else 403
            return web.json_response({"status": "error", "message": "Resume not authorized"}, status=status)
        admitted = getattr(self, "_turn_context", None)
        if current.user_id != user_id or (
            admitted is not None and (current.user_id, current.tenant_id) != (admitted.user_id, admitted.tenant_id)
        ):
            return web.json_response({"status": "error", "message": "Resume not authorized"}, status=403)

        gate = ToolGate(self.request, current)
        _resume_hitl_token = set_current_web_session(session_id)
        try:
            with protected_dispatch(current, gate):
                response = await self._handle_hitl_resume_inner(
                    hitl_response=hitl_response,
                    agent=agent,
                    session_id=session_id,
                    user_id=user_id,
                    tenant_id=current.tenant_id,
                    request_session=request_session,
                )
            if gate.denial is not None:
                return web.json_response({"error": "Tool execution was not authorized"}, status=gate.denial_status)
            return response
        finally:
            reset_current_web_session(_resume_hitl_token)

    async def _handle_hitl_resume_inner(
        self,
        hitl_response: dict,
        agent: Any,
        session_id: Optional[str],
        user_id: Optional[str],
        tenant_id: str,
        request_session: Any,
    ) -> web.Response:
        """Inner implementation of _handle_hitl_resume (ContextVar already set)."""
        # Lazy imports — keep module-level free of parrot.human dependency.
        from parrot.human import get_default_human_manager as _gm  # noqa: PLC0415
        from parrot.human.models import HumanResponse, InteractionStatus, InteractionType, PromptState  # noqa: PLC0415
        from parrot.human.suspended_store import SuspendedExecutionStore  # noqa: PLC0415

        # ── 1. Parse hitl_response body ──────────────────────────────────
        turn_id: str = hitl_response.get("turn_id", "")
        value = hitl_response.get("value")
        response_type_raw: Optional[str] = hitl_response.get("response_type")
        # OQ-1: turn_id == interaction_id (one correlation contract)
        interaction_id: str = turn_id

        if not interaction_id:
            return web.json_response(
                {"status": "error", "message": "hitl_response.turn_id is required"},
                status=400,
            )

        # ── 2. Respondent from authenticated session only ─────────────────
        respondent = resolve_user_id(None, request_session)
        if not respondent or respondent != user_id:
            self.logger.warning(
                "AgentTalk resume: unauthenticated resume attempt for %s",
                interaction_id,
            )
            return web.json_response(
                {"status": "error", "message": "unauthenticated"},
                status=403,
            )

        # ── 3. Manager lookup ─────────────────────────────────────────────
        hitl_manager = _gm()
        if hitl_manager is None:
            return web.json_response(
                {"status": "error", "message": "HITL service unavailable"},
                status=503,
            )

        # ── 4. Three-state TTL/tombstone check (BEFORE respondent gate) ─────
        #   - hitl:result exists  → already answered (idempotency tombstone)
        #   - hitl:interaction exists, no result → alive → proceed to gate
        #   - neither exists → expired (fast informational reply)
        # Checking TTL first lets expired interactions return "expired" rather
        # than "forbidden" (which would be misleading when the key just expired).
        existing_result = await hitl_manager.get_result(interaction_id)
        if existing_result is not None:
            self.logger.info(
                "AgentTalk resume: interaction %s already answered (tombstone)",
                interaction_id,
            )
            return web.json_response(
                {"status": "already_answered", "interaction_id": interaction_id},
                status=200,
            )

        interaction_alive = await hitl_manager._load_interaction(interaction_id)
        if interaction_alive is None:
            self.logger.info(
                "AgentTalk resume: interaction %s expired (no key in Redis)",
                interaction_id,
            )
            return web.json_response(
                {"status": "expired", "interaction_id": interaction_id},
                status=200,
            )

        # ── 5. is_valid_respondent gate (after TTL check, before write) ───
        if not await hitl_manager.is_valid_respondent(interaction_id, respondent):
            self.logger.warning(
                "AgentTalk resume: respondent '%s' rejected for interaction %s",
                respondent,
                interaction_id,
            )
            return web.json_response(
                {"status": "error", "message": "forbidden: not the intended respondent"},
                status=403,
            )

        # Resolve the trusted host identity BEFORE recording the response: that
        # write is one-shot, so a hook failure after it would strand the
        # suspended turn as "already_answered" (FEAT-1058).
        authorized_identity = await self._session_identity()
        redis_client = await hitl_manager._get_redis()
        sus_store = SuspendedExecutionStore(redis_client)
        suspended = await sus_store.load(interaction_id)
        if suspended is None or not suspended.matches_turn(
            interaction_id=interaction_id,
            bot_name=agent.name,
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=session_id,
        ):
            return web.json_response({"status": "error", "message": "Resume not authorized"}, status=403)

        authorization = nullcontext()
        if authorized_identity is not None:
            authorization = agent.session(
                request=self.request,
                session_id=suspended.session_id,
                user_id=suspended.user_id,
                authorized_identity=authorized_identity,
            )

        # Entered once and held through the resume: a denial surfaces before
        # anything is consumed, and no second evaluation can fail after it.
        async with authorization as authorized_bot:
            # ── 6. Record the response in the HITL ledger ─────────────────────
            response_type: "InteractionType" = interaction_alive.interaction_type
            if response_type_raw:
                try:
                    response_type = InteractionType(response_type_raw)
                except ValueError:
                    response_type = InteractionType.FREE_TEXT

            human_response = HumanResponse(
                interaction_id=interaction_id,
                respondent=respondent,
                response_type=response_type,
                value=value,
                response_id=hitl_response.get("response_id"),
                delivery_id=hitl_response.get("delivery_id"),
            )
            try:
                verdict = await hitl_manager.receive_response(human_response)
            except HitlAuditUnavailable:
                self.logger.exception("AgentTalk resume: durable response receipt failed for %s", interaction_id)
                return web.json_response(
                    {"status": "error", "message": "HITL audit unavailable"},
                    status=503,
                )
            self.logger.info(
                "AgentTalk resume: recorded response for interaction %s by %s",
                interaction_id,
                respondent,
            )

            # A recorded submission is not necessarily a winning answer. Partial,
            # ignored, and escalating responses must leave the suspended tool loop
            # available for the eventual terminal result.
            result = await hitl_manager.get_result(interaction_id)
            if result is None:
                return web.json_response(
                    {"status": "pending", "interaction_id": interaction_id},
                    status=202,
                )
            # Another outcome (a timeout, or a concurrent responder) may have won
            # between the tombstone check above and this submission.
            lost = result.status != InteractionStatus.COMPLETED or (
                (bool(result.responses) or result.escalated)
                and all(item.response_id != human_response.response_id for item in result.responses)
            )
            # A concurrent retry with an identical response_id also matches the result.
            # Only the submission that won the manager's atomic transition may resume.
            if lost or verdict not in (PromptState.COMPLETED, PromptState.APPROVED, PromptState.REJECTED):
                return web.json_response(
                    {"status": "already_answered", "interaction_id": interaction_id},
                    status=200,
                )

            # Resume the same snapshot authorized before recording this response.
            resume_state = {
                "session_id": suspended.session_id,
                "messages": suspended.messages,
                "tool_call_id": suspended.tool_call_id,
                "agent_name": suspended.agent_name,
            }

            self.logger.info(
                "AgentTalk resume: calling agent.resume for session %s " "(interaction=%s, tool_call_id=%s)",
                suspended.session_id,
                interaction_id,
                suspended.tool_call_id,
            )

            try:
                resume_context: HitlMessageContext | None = None
                resume_journal = None
                if (
                    interaction_alive.correlation_id is not None
                    and interaction_alive.source_message_id is not None
                    and interaction_alive.source_message_received_at is not None
                    and interaction_alive.source_agent is not None
                ):
                    resume_context = HitlMessageContext(
                        correlation_id=interaction_alive.correlation_id,
                        source_message_id=interaction_alive.source_message_id,
                        received_at=interaction_alive.source_message_received_at,
                        source_agent=interaction_alive.source_agent,
                        user_id=interaction_alive.originator,
                        session_id=interaction_alive.session_id,
                        channel=interaction_alive.channel,
                    )
                    resume_journal = await hitl_manager.get_event_journal()

                # Terminal ownership and trusted context are established before
                # consuming the one-shot suspended state.
                await sus_store.delete(interaction_id)

                if resume_context is None:
                    async with _resume_session(
                        agent, authorized_bot, suspended.session_id, suspended.user_id or user_id
                    ) as bot:
                        ai_message = await bot.resume(
                            session_id=suspended.session_id,
                            user_input=str(value) if value is not None else "",
                            state=resume_state,
                        )
                else:
                    async with hitl_message_scope(
                        resume_journal,
                        question=interaction_alive.question,
                        source_agent=interaction_alive.source_agent,
                        user_id=interaction_alive.originator,
                        session_id=interaction_alive.session_id,
                        channel=interaction_alive.channel,
                        resume_context=resume_context,
                    ):
                        async with _resume_session(
                            agent, authorized_bot, suspended.session_id, suspended.user_id or user_id
                        ) as bot:
                            ai_message = await bot.resume(
                                session_id=suspended.session_id,
                                user_input=str(value) if value is not None else "",
                                state=resume_state,
                            )
            except HumanInteractionInterrupt:
                # A second ask_human during resume → let the TASK-1382 catch handle it
                # by re-raising (the suspend handler of AgentTalk._post_with_agent catches it).
                raise
            except HitlAuditUnavailable:
                self.logger.exception("AgentTalk resume: durable HITL audit failed for %s", interaction_id)
                return web.json_response(
                    {"status": "error", "message": "HITL audit unavailable"},
                    status=503,
                )
            except Exception as exc:
                public = self._public_error_response(exc)
                if public is not None:
                    return public
                self.logger.exception(
                    "AgentTalk resume: agent.resume failed for session %s: %s",
                    suspended.session_id,
                    exc,
                )
                return web.json_response(
                    {"status": "error", "message": f"resume failed: {exc}"},
                    status=500,
                )

            # Return the resumed response as a normal success reply.
            return self._format_response(
                ai_message,
                "json",
                {},
                user_id=suspended.user_id or user_id,
                user_session=session_id,
                response_time_ms=None,
                agent_name=suspended.agent_name or (agent.name if agent else ""),
                session_id=session_id,
                client_message_id=None,
            )

    @with_request_caller
    async def post(self):
        """
        POST handler for agent interaction. PBAC-guarded via requires_permission.

        Endpoint: POST /api/v1/agents/chat/{agent_id}

        Access is checked against PBAC policies for ``agent:chat`` action.
        Missing authorization or an unavailable PDP prevents the turn.

        Request body::

            {
                "agent_name": "my_agent",
                "query": "What is the weather like?",
                "session_id": "optional-session-id",
                "user_id": "optional-user-id",
                "stream": false,
                "output_mode": "json|html|markdown|terminal|default",
                "search_type": "similarity",
                "use_vector_context": true,
                "format_kwargs": {
                    "show_metadata": true,
                    "show_sources": true
                }
            }

        If the user's session contains a ToolManager (configured via PATCH),
        it will temporarily replace the agent's built-in ToolManager for the
        duration of this request and be restored afterwards.

        .. deprecated::
            Passing ``tools``, ``mcp_servers``, or ``tool_config`` inline in
            POST is deprecated.  Use ``PATCH /api/v1/agents/chat/{agent_id}``
            to configure tools and MCP servers instead.

        Returns:
        - JSON response if output_mode is 'json' or Accept header is application/json
        - HTML page if output_mode is 'html' or Accept header is text/html
        - Markdown/plain text otherwise
        - When ``stream=true``: HTTP chunked ``text/plain`` response.  Text
          chunks arrive progressively; the final chunk (after a ``\\n\\x00``
          separator) is a JSON object with the AIMessage metadata envelope.
        - ``stream_format`` (``"chunked"`` default | ``"sse"``, case-insensitive) or
          ``Accept: text/event-stream`` selects Server-Sent Events (``X-Parrot-Stream: sse``) with the events
          chunk, tool_event, message, auth_required, suggestions, done / error; the body field wins; any other
          value → HTTP 400.
        """
        # Ordered before any await: a logout from here on refuses this turn a shared REPL worker.
        repl_registry = getattr(self.request, "app", {}).get("repl_pool_registry")
        ticket = self.request.get("repl_ticket") if isinstance(self.request, web.Request) else None
        if ticket is None and repl_registry is not None:
            ticket = repl_registry.ticket()
        self._repl_ticket = ticket

        # PBAC agent access guard — real-time policy evaluation (agent:chat)
        agent_id_param = self.request.match_info.get("agent_id", "*")
        pbac_denied = await self._check_pbac_agent_access(
            agent_id=agent_id_param,
            action="agent:chat",
        )
        if pbac_denied is not None:
            return pbac_denied

        context = getattr(self, "_turn_context", None)
        if context is None:
            raise web.HTTPServiceUnavailable(reason="Agent authorization context unavailable")
        gate = ToolGate(self.request, context)
        with protected_dispatch(context, gate):
            return await self._post_admitted(gate)

    async def _post_admitted(self, gate: ToolGate) -> web.Response:
        """Keep preparation, lease acquisition and dispatch under the same authorization."""
        qs = self.query_parameters(self.request)
        method_name = self.request.match_info.get("method_name", None)
        await enforce_agent_talk_rate_limit(self.request)

        try:
            attachments, data = await self.handle_upload()
        except web.HTTPUnsupportedMediaType:
            # if no file is provided, then is a JSON request:
            data = await self.request.json()
            attachments = {}

        # Vector-search arguments are client input on every path below.
        if isinstance(data, dict):
            sanitize_search_params(data)

        # Method for extract session and user information:
        user_id, user_session = await self._get_user_session(data)
        request_session = None
        try:
            request_session = getattr(self.request, "session", None) or await get_session(self.request)
        except AttributeError:
            pass
        except RuntimeError:
            # Without configured session storage a POST runs sessionless; a failed load still surfaces.
            if self.request.get(SESSION_STORAGE) is not None:
                raise

        # Support method invocation via body or query parameter in addition to the
        # /{agent_id}/{method_name} route so clients don't need to construct a
        # different URL for maintenance operations like refresh_data.
        method_name = method_name or data.pop("method_name", None) or qs.get("method_name")
        # Get the agent — user bots win over system bots when both could match.
        agent_or_response, is_user_bot = await self._resolve_bot(data)
        if isinstance(agent_or_response, web.Response):
            return agent_or_response
        if agent_or_response is None:
            agent_name = self._get_agent_name(data) or "<unknown>"
            return self.error(f"Agent '{agent_name}' not found.", status=404)
        agent: AbstractBot = agent_or_response

        async def continue_request() -> web.Response:
            """Run the parsed request while preserving its ingress context."""

            continuation = self._run_agent_request(
                agent,
                gate=gate,
                data=data,
                attachments=attachments,
                qs=qs,
                method_name=method_name,
                user_id=user_id,
                user_session=user_session,
                request_session=request_session,
                is_user_bot=is_user_bot,
            )
            if method_name and data.get("background", False):
                # The acknowledgement is published only after method validation.
                # The task owns the complete session/lock lifetime after responding.
                self._background_ready = asyncio.get_running_loop().create_future()
                task = asyncio.create_task(continuation)
                _BACKGROUND_AGENT_REQUESTS.add(task)
                task.add_done_callback(self._finish_background_request)
                try:
                    return await asyncio.shield(self._background_ready)
                except asyncio.CancelledError:
                    # The continuation still owns its lock/session. If its caller
                    # disconnected before acknowledgement, nobody will await a
                    # later setup failure: explicitly observe that future.
                    self._background_ready.add_done_callback(self._observe_abandoned_background_request)
                    raise
            return await continuation

        question = data.get("query")
        journal = getattr(agent, "hitl_journal", None)
        if data.get("hitl_response") is not None or journal is None or not isinstance(question, str):
            return await continue_request()

        try:
            async with hitl_message_scope(
                journal,
                question=question,
                source_agent=agent.name,
                user_id=resolve_user_id(self.request, request_session),
                session_id=user_session,
                channel="web",
            ):
                return await continue_request()
        except HitlAuditUnavailable:
            self.logger.exception("AgentTalk ingress audit failed before request execution")
            return web.json_response(
                {"status": "error", "message": "HITL audit unavailable"},
                status=503,
            )

    def _observe_abandoned_background_request(self, future: asyncio.Future[web.Response]) -> None:
        """Retrieve setup errors after the HTTP acknowledgement waiter leaves."""
        if not future.cancelled() and (error := future.exception()) is not None:
            self.logger.error(
                "Background agent request failed after caller disconnected",
                exc_info=(type(error), error, error.__traceback__),
            )

    def _finish_background_request(self, task: asyncio.Task[web.Response]) -> None:
        """Publish early validation failures and retrieve detached task errors."""
        _BACKGROUND_AGENT_REQUESTS.discard(task)
        ready = self._background_ready
        if task.cancelled():
            if not ready.done():
                ready.cancel()
            return
        error = task.exception()
        if error is not None:
            if not ready.done():
                ready.set_exception(error)
            else:
                self.logger.error("Background agent request failed", exc_info=(type(error), error, error.__traceback__))
            return
        response = task.result()
        if not ready.done():
            ready.set_result(response)
        elif response.status >= 400:
            self.logger.error("Background agent request returned HTTP %s", response.status)

    async def _run_agent_request(
        self,
        agent: AbstractBot,
        *,
        runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None,
        **kwargs: Any,
    ) -> web.Response:
        """Run one request, measuring the whole turn when the agent opts in (FEAT-1037).

        Disabled agents take the unmeasured path unchanged. Enabled ones own one recorder from just
        before the lease to the terminal response; non-streaming responses get a Server-Timing header.
        """
        if getattr(agent, "collect_turn_performance", False) is not True:
            return await self._run_agent_request_unmeasured(agent, runner=runner, **kwargs)
        from parrot.observability.turn import capture_turn_performance, server_timing_header

        response: Optional[web.StreamResponse] = None
        recorder = None
        self._turn_emit_target = agent
        try:
            with capture_turn_performance(boundary="agent_talk", streaming=False) as recorder:
                response = await self._run_agent_request_unmeasured(agent, runner=runner, **kwargs)
                recorder.streaming = bool(getattr(response, "prepared", False))
                # A paused turn may already be finished by the inner scope; finish() is then a no-op.
                recorder.finish("failed" if response.status >= 500 or response.status == 429 else "success")
        finally:
            summary = recorder.summary if recorder is not None else None
            if summary is not None:
                if response is not None and not getattr(response, "prepared", False):
                    response.headers["Server-Timing"] = server_timing_header(summary)
                await self._turn_emit_target._emit_turn_performance(summary)
        return response

    async def _run_agent_request_unmeasured(
        self,
        agent: AbstractBot,
        *,
        runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None,
        **kwargs: Any,
    ) -> web.Response:
        """Run one request on the caller's scoped instance of ``agent`` (FEAT-969).

        ``runner`` replaces the chat body (``_post_with_agent``) with another operation on the leased
        instance, under the same lock, tool binding and lease release.

        Leases the instance of ``(tenant, agent, user, session)`` from the ``BotManager``, runs the request
        against it under that instance's own lock and releases the lease in ``finally`` — so streaming,
        background tasks, cancellation and HITL pauses all release. Falls back to the shared ``agent`` when no
        scoped instance applies (user bot, opt-out, anonymous caller, no manager). A per-user cap answers 429
        and a failed scoped build 503; neither falls back to the shared bot.
        """
        from ..manager.manager import ScopedBotBuildError
        from ..manager.scoped import ScopedBotLimitError

        from parrot.observability.turn import current_turn_recorder

        _lease_started = time.perf_counter()
        try:
            entry = await self._lease_scoped_agent(
                agent,
                user_id=kwargs.get("user_id"),
                user_session=kwargs.get("user_session"),
                is_user_bot=bool(kwargs.get("is_user_bot")),
            )
        except ScopedBotLimitError as exc:
            return web.json_response(
                {"error": "Too many active conversations for this agent. Retry later."},
                status=429,
                headers={"Retry-After": str(exc.retry_after), "Cache-Control": "no-store"},
            )
        except ScopedBotBuildError:
            self.logger.exception("Scoped instance of agent '%s' could not be built", agent.name)
            return web.json_response(
                {"error": "The agent is temporarily unavailable."},
                status=503,
                headers={"Cache-Control": "no-store"},
            )
        finally:
            rec = current_turn_recorder()
            if rec is not None:
                rec.add("scoped_setup_ms", (time.perf_counter() - _lease_started) * 1000)
        target = entry.bot if entry is not None else agent
        if rec is not None:
            self._turn_emit_target = target
        try:
            return await self._run_locked(target, runner=runner, **kwargs)
        finally:
            if entry is not None:
                await self.request.app.get("bot_manager").release_scoped_bot(entry)

    async def _run_locked(
        self,
        agent: AbstractBot,
        *,
        runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None,
        **kwargs: Any,
    ) -> web.Response:
        """Serialize HTTP users of a bot instance and restore exact tool/client bindings."""
        lock = getattr(agent, "_http_request_lock", None)
        if lock is None:
            # No await between lookup and assignment: all handlers for this bot
            # use the same lock, including requests using the default manager.
            lock = agent._http_request_lock = asyncio.Lock()
        async with lock:
            # The request may swap the user's tool manager in; callers outside it keep the shared one.
            # Every client that runs the agent's tools is bound, a model-switching secondary included.
            with local_attributes(*tool_manager_targets(agent)):
                try:
                    if runner is not None:
                        return await runner(agent)
                    return await self._post_with_agent(agent, **kwargs)
                except DatasetPolicyError as exc:
                    self.logger.error("Refusing request for agent '%s': %s", agent.name, exc)
                    return self.json_response({"error": POLICY_ERROR_MESSAGE}, status=503)

    async def _lease_scoped_agent(
        self, agent: AbstractBot, *, user_id: Optional[str], user_session: Optional[str], is_user_bot: bool
    ) -> "ScopedBotEntry | None":
        """Build the HTTP ``UserContext`` (channel ``"http"``, server-resolved tenant) and lease the scope.

        Returns None for a user bot or when no BotManager is installed. The tenant comes only from
        the admitted context or, for a separate runner, the host scope resolver.
        """
        if is_user_bot:
            return None
        manager = self.request.app.get("bot_manager")
        if manager is None:
            return None
        admitted = getattr(self, "_turn_context", None)
        tenant = (
            admitted.tenant_id if admitted is not None else await resolve_request_tenant(self.request.app, self.request)
        )
        user_context = UserContext(channel="http", user_id=str(user_id or ""), session_id=user_session, tenant=tenant)
        return await manager.lease_scoped_bot(agent, user_context)

    async def _post_with_agent(
        self, agent: AbstractBot, *, gate: ToolGate | None = None, **kwargs: Any
    ) -> web.Response:
        """Keep direct callers and HTTP turns protected through stream iteration and cleanup."""
        if gate is None:
            context = await authorize_protected_action(self.request, action="agent:chat", resource_name=agent.name)
            if context is None:
                raise web.HTTPServiceUnavailable(reason="Agent authorization context unavailable")
            gate = ToolGate(self.request, context)
        elif gate.context is not getattr(self, "_turn_context", None):
            raise web.HTTPServiceUnavailable(reason="Agent authorization context unavailable")

        # A background method can outlive the POST acknowledgement. Scope it to the locked turn.
        with protected_dispatch(gate.context, gate):
            response = await self._run_authorized_turn(agent, gate=gate, **kwargs)
        # A completed stream has already sent its terminal frame, even when prepared is now false.
        if gate.denial is not None and isinstance(response, web.Response):
            return web.json_response({"error": "Tool execution was not authorized"}, status=gate.denial_status)
        return response

    async def _run_authorized_turn(
        self,
        agent: AbstractBot,
        *,
        gate: ToolGate,
        data: Dict[str, Any],
        attachments: Dict[str, Any],
        qs: Dict[str, Any],
        method_name: Optional[str],
        user_id: Optional[str],
        user_session: Optional[str],
        request_session: Any,
        is_user_bot: bool,
    ) -> web.Response:
        """Continue with the exact caller and tenant authorized at admission."""
        app = self.request.app
        session_id = user_session
        agent_name = agent.name

        data.pop("permission_context", None)
        if data.pop("tenant", None) is not None:
            self.logger.warning("Ignoring client-supplied 'tenant' for agent %s (FEAT-707)", agent_name)
        if "persist_turn" in data:
            data.pop("persist_turn")
            self.logger.warning("Ignoring client-supplied 'persist_turn' for agent %s (FEAT-975)", agent_name)
        explicit_context = data.get("dataset_context") is not None
        try:
            dataset_context = await self._resolve_dataset_context(agent, data, request_session)
        except UnknownDatasetContextError as exc:
            return self.error(str(exc), status=404)
        except ValueError as exc:
            return self.error(str(exc), status=400)
        permission_context = gate.context
        tenant = permission_context.tenant_id

        repl_key = None
        login = getattr(request_session, "session_id", None)
        # Only the authenticated caller's own turn may lease: logout invalidates by that identity,
        # so an impersonated (or host-overridden) user_id keeps a private REPL.
        own_identity = bool(user_id) and str(user_id) == str(resolve_user_id(self.request, request_session))
        if tenant and own_identity and login and user_session:
            from parrot.tools.repl_worker.registry import ReplSessionKey  # noqa: PLC0415

            try:
                repl_key = ReplSessionKey(
                    agent=agent_name,
                    tenant=tenant,
                    principal=user_id,
                    login=login,
                    conversation=user_session,
                )
            except ValidationError:
                # The exception text carries identity values, so it is not logged.
                self.logger.debug("Agent %s: no valid REPL session key; the turn keeps a private REPL", agent_name)

        # Load user's tool_manager from session (configured via PATCH).
        # User-defined bots own their own ToolManager in the session cache
        # (built when the bot was instantiated from the DB row), so the
        # per-system-bot ToolManager swap is not applicable to them.
        user_tool_manager = None
        if request_session and not is_user_bot:
            session_key = f"{agent_tooling_ref(agent)}_tool_manager"
            user_tool_manager = request_session.get(session_key)
            if user_tool_manager is None:
                user_tool_manager = await self._hydrate_cold_session(agent, request_session, user_id)
            user_tool_manager = await self._apply_user_toolkit_overrides(agent, request_session, user_tool_manager)

        # FEAT-889: no brain admin grant unless this request's own PBAC check sets it.
        brain_admin_grant.set(False)

        # Deprecation: strip inline tool config from POST body to prevent
        # leaking into **kwargs, but warn that PATCH should be used instead.
        for _dep_key in ("tools", "mcp_servers", "tool_config"):
            if _dep_key in data:
                data.pop(_dep_key)
                self.logger.warning(
                    "POST with '%s' is deprecated. Use PATCH /api/v1/agents/chat/%s "
                    "to configure tools and MCP servers.",
                    _dep_key,
                    agent.name,
                )

        query = data.pop("query", None)
        # task background:
        use_background = data.pop("background", False)
        # HTTP streaming: chunked text/plain (default) or Server-Sent Events (FEAT-952):
        use_stream = data.pop("stream", False)
        # FEAT-952: framing selector, popped unconditionally so it never reaches the bot; a client "sse" key would
        # collide with the explicit sse= keyword passed to _handle_stream_response next to **data.
        # Validate before JSON-only and HITL branches too: invalid selectors are always HTTP 400.
        stream_format = data.pop("stream_format", None)
        data.pop("sse", None)
        data.pop("tool_gate", None)
        try:
            stream_framing = self._resolve_stream_format(stream_format)
        except ValueError as exc:
            return self.error(str(exc), status=400)

        # Determine output mode
        # output_mode = self._get_output_mode(self.request)
        # Determine output format
        output_format = self._get_output_format(data, qs)
        # Coerce the request's output_mode to a valid OutputMode enum member.
        # Unknown values (e.g. a frontend mode the backend doesn't implement)
        # fall back to DEFAULT instead of leaking a raw string into bot.ask(),
        # which would crash the renderer dispatch with "No renderer registered".
        output_mode = data.pop("output_mode", OutputMode.DEFAULT)
        if isinstance(output_mode, str):
            try:
                output_mode = OutputMode(output_mode.lower())
            except ValueError:
                self.logger.warning(
                    "Unknown output_mode '%s' in request; falling back to DEFAULT.",
                    output_mode,
                )
                output_mode = OutputMode.DEFAULT

        # Extract parameters for ask()
        search_type = data.pop("search_type", "similarity")
        return_sources = data.pop("return_sources", True)
        use_vector_context = data.pop("use_vector_context", True)
        use_conversation_history = data.pop("use_conversation_history", True)
        # Client-generated message ID — used as turn_id in ChatStorage
        # so frontend and backend share the same identifier for dedup.
        client_message_id = data.pop("message_id", None)
        followup_turn_id = data.pop("turn_id", None)
        followup_data = data.pop("data", None)
        # FEAT-249 Mode B: opt-in backend bifurcation.  When True and a FULL
        # mode session is active, structured outputs are published via the Redis
        # transport to the /ws/userinfo channel keyed by session_id.  Default
        # False — frontend-driven path is unchanged when this flag is absent.
        avatar_bifurcate: bool = bool(data.pop("avatar_bifurcate", False))
        # FEAT-752 rev 0.3: opt-in trailing chips frame on the stream path; popped so it never reaches the bot.
        suggestions_trailer: bool = bool(data.pop("suggestions_trailer", False))

        # FEAT-204: HITL resume branch — detect hitl_response tag in the body.
        # Shape: {"hitl_response": {"turn_id": "<interaction_id>", "value": ...,
        #                           "response_type": "<optional>"}}
        # Handled BEFORE bot.ask() (in the turn's try block below) so the resume can
        # run to a success reply on the same request that carries the human's answer.
        hitl_response = data.pop("hitl_response", None)
        if hitl_response is not None and not explicit_context:
            # FEAT-949: the resumed tool loop reads the same session catalog a normal turn would.
            dataset_context = await self._suspended_dataset_context(
                agent, hitl_response, dataset_context, tenant_id=tenant, user_id=user_id, session_id=session_id
            )

        # FEAT-197: Infographic mode is not compatible with streaming — the
        # final envelope must carry the signed URL atomically.
        if output_mode in (OutputMode.INFOGRAPHIC, OutputMode.INTERACTIVE):
            # These modes attach an artifact (signed URL) that must be delivered
            # atomically in the final envelope — incompatible with streaming.
            use_stream = False  # force-disable streaming for these modes

        # Prepare ask() parameters
        format_kwargs = data.pop("format_kwargs", {})
        response = None

        # Custom LLM: honoured only for a superuser or an agent that opts in (FEAT-956).
        await restrict_llm_override(self.request, agent, data)
        llm = data.pop("llm", None)

        # Extract ws_channel_id for notification
        ws_channel_id = data.pop("ws_channel_id", None)

        # FEAT-146: Set the current_web_session ContextVar so WebHumanTool can
        # resolve the active WebSocket channel without being passed it explicitly.
        # Reset in the finally block below to ensure clean teardown.
        _hitl_token = set_current_web_session(ws_channel_id or session_id)
        start_time = time.perf_counter()  # safe default; overwritten inside try

        _ws_originals = {}
        original_tool_manager = agent.tool_manager
        original_enable_tools = agent.enable_tools
        upload_errors = None
        turn_auth = None
        turn_scope = contextlib.AsyncExitStack()
        # The turn's failure, handed to turn_scope so a cleanup error never replaces it. The except
        # branches that return a response swallow it, so sys.exc_info() is empty by the finally.
        turn_error: Optional[BaseException] = None
        try:
            # --- WebSearchAgent-specific flags ---
            if isinstance(agent, WebSearchAgent):
                _ws_flag_keys = {
                    "contrastive_search": bool,
                    "contrastive_prompt": str,
                    "synthesize": bool,
                    "synthesize_prompt": str,
                }
                for key, expected_type in _ws_flag_keys.items():
                    if key in data:
                        value = data.pop(key)
                        _ws_originals[key] = getattr(agent, key, None)
                        setattr(agent, key, expected_type(value))
                if _ws_originals:
                    self.logger.info(
                        "WebSearchAgent '%s': applied per-request flags: %s",
                        agent.name,
                        list(_ws_originals.keys()),
                    )

            mcp_owner = user_id if own_identity and user_id == permission_context.user_id else None
            if isinstance(user_tool_manager, ToolManager):
                owner = user_tool_manager
                user_tool_manager = session_mcp.session_manager(owner, original_tool_manager)
                await self._shadow_refused_session_servers(
                    user_tool_manager, owner, original_tool_manager, tenant, mcp_owner
                )
            if mcp_owner and not is_user_bot and request_session:
                key = session_mcp.session_mcp_key(request_session, agent, mcp_owner, tenant)
                descriptors = session_mcp.read_servers(request_session, key)
                if descriptors or getattr(agent, "enable_mcp_restore", False):
                    configs = await self._authorized_mcp_servers(agent, descriptors, tenant, mcp_owner)
                    user_tool_manager = await self._request_mcp_tools(
                        turn_scope, agent, request_session, user_tool_manager, configs, tenant, descriptors
                    )

            # Filter after reconnecting, inside the scope that owns cleanup on all exits.
            if isinstance(user_tool_manager, ToolManager):
                await self._sync_brain_admin_tools(agent, user_tool_manager)
                await self._filter_tools_for_user(user_tool_manager)

            # Temporarily swap in user's ToolManager if configured via PATCH
            if user_tool_manager is not None:
                agent.tool_manager = user_tool_manager
                agent.enable_tools = user_tool_manager.tool_count() > 0
                with contextlib.suppress(Exception):
                    agent.sync_tools()
                self.logger.debug(
                    "Swapped agent '%s' tool_manager with user's session ToolManager (%d tools).",
                    agent.name,
                    user_tool_manager.tool_count(),
                )

            if hitl_response is not None:
                # The resumed tool loop runs with the user's tools, as the suspended turn did. A second
                # ask_human during it is suspended by the HumanInteractionInterrupt handler below, with
                # this resume's dataset context.
                await self._bind_session_datasets(
                    agent,
                    request_session,
                    dataset_context,
                    turn_scope,
                    evict_tables=False,
                    repl_key=repl_key,
                    permission_context=permission_context,
                )
                return await self._handle_hitl_resume(
                    hitl_response=hitl_response,
                    agent=agent,
                    session_id=session_id,
                    user_id=user_id,
                    request_session=request_session,
                )

            await self._bind_session_datasets(
                agent,
                request_session,
                dataset_context,
                turn_scope,
                repl_key=repl_key,
                permission_context=permission_context,
            )

            self._turn_auth_pending = turn_scope.enter_context(collect_auth_requirements())
            turn_scope.enter_context(track_turn())
            async with agent.session(
                request=self.request,
                app=app,
                user_id=user_id,
                session_id=user_session,
                authorized_identity=await self._session_identity(),
            ) as bot:
                if method_name:
                    return await self._execute_agent_method(
                        bot=bot,
                        method_name=method_name,
                        data=data,
                        attachments=attachments,
                        use_background=use_background,
                    )
                upload_result = await self._persist_attachments(bot, attachments)
                if not query:
                    return await self._handle_attachments(agent, upload_result)
                upload_errors = upload_result.get("errors") if isinstance(upload_result, dict) else None
                if upload_errors:
                    self.logger.warning(
                        "Upload errors will be surfaced in response metadata: %s",
                        upload_errors,
                    )
                if use_stream:
                    return await self._handle_stream_response(
                        bot=bot,
                        query=query,
                        session_id=session_id,
                        user_id=user_id,
                        search_type=search_type,
                        return_sources=return_sources,
                        use_vector_context=use_vector_context,
                        use_conversation_history=use_conversation_history,
                        output_mode=output_mode,
                        format_kwargs=format_kwargs,
                        llm=llm,
                        agent_name=agent_name,
                        client_message_id=client_message_id,
                        avatar_bifurcate=avatar_bifurcate,
                        suggestions_trailer=suggestions_trailer,
                        sse=(stream_framing == "sse"),
                        tool_gate=gate,
                        permission_context=permission_context,
                        tenant=tenant,
                        **data,
                    )
                if followup_turn_id and followup_data is not None:
                    start_time = time.perf_counter()
                    response: AIMessage = await bot.followup(
                        question=query,
                        turn_id=followup_turn_id,
                        data=followup_data,
                        permission_context=permission_context,
                        session_id=session_id,
                        user_id=user_id,
                        llm=llm,
                        use_conversation_history=use_conversation_history,
                        output_mode=output_mode,
                        format_kwargs=format_kwargs,
                        **data,
                    )
                else:
                    start_time = time.perf_counter()
                    # NOTE (FEAT-249 Mode B): avatar_bifurcate is intentionally
                    # a no-op on this non-streaming path.  FULL mode always
                    # streams, so structured-output publishing via Redis only
                    # happens inside _handle_stream_response above.
                    response: AIMessage = await bot.ask(
                        question=query,
                        session_id=session_id,
                        user_id=user_id,
                        search_type=search_type,
                        return_sources=return_sources,
                        use_vector_context=use_vector_context,
                        use_conversation_history=use_conversation_history,
                        output_mode=output_mode,
                        turn_id=client_message_id,
                        permission_context=permission_context,
                        format_kwargs=format_kwargs,
                        llm=llm,
                        tenant=tenant,
                        **data,
                    )
                if gate.denial is not None:
                    return web.json_response({"error": "Tool execution was not authorized"}, status=gate.denial_status)
                turn_auth = self._turn_auth_requirement(response)
        except SessionDeletedError as exc:
            turn_error = exc
            # BaseHandler.error maps only 400/401/403/404/406/412/428; a 410/503
            # through it would answer 400, so use json_response directly.
            return self.json_response({"message": "This conversation was deleted"}, status=410)
        except HydrationUnavailableError as exc:
            turn_error = exc
            self.logger.error("AgentTalk: conversation history unavailable (fail closed): %s", exc)
            return self.json_response({"message": "Conversation history is temporarily unavailable"}, status=503)
        except (AuthorizationRequired, CredentialRequired) as exc:
            turn_error = exc
            # Translate the exception into a structured envelope so the web
            # frontend can render a "Connect" pill.  HTTP 200 — the chat call
            # succeeded; the envelope IS the agent's reply.
            payload = exc.to_payload() if isinstance(exc, AuthorizationRequired) else exc.to_payload(tool_name=None)
            pending = getattr(self, "_turn_auth_pending", None) or []
            if not any(item.provider == payload.provider and item.tool_name == payload.tool_name for item in pending):
                auth_count = len(pending) + 1
            else:
                auth_count = len(pending)
            tracker = current_turn_tracker()
            retry_safe = self._retry_safe(
                auth_requirements=auth_count,
                reported_tool_calls=tracker.dispatches if tracker is not None else 0,
            )
            envelope = AuthRequiredEnvelope(**payload.model_dump(), retry_safe=retry_safe)
            return web.json_response(envelope.model_dump(), status=200)
        except HumanInteractionInterrupt as exc:
            turn_error = exc
            # FEAT-204: SUSPEND path — the agent's SuspendingWebHumanTool raised
            # this interrupt instead of blocking.  Persist the tool-loop state,
            # rehydrate the interaction, and return a structured paused envelope.
            # HTTP 200 — the paused envelope IS the agent's turn.
            interaction_id = exc.interaction_id or ""
            _agent_name = exc.agent_name or (agent.name if agent else "") or ""
            self.logger.info(
                "AgentTalk: HITL suspend for interaction %s (agent=%s)",
                interaction_id,
                _agent_name,
            )
            # Initialise defaults in case manager/interaction are unavailable.
            interaction_type_str = "free_text"
            question = exc.prompt or ""
            context = None
            options = None
            form_schema = None
            default_response = None
            deadline = None
            delivery_id = None
            try:
                # Lazy imports to avoid module-level dependency on parrot.human
                # (which would prevent agent.py from loading in environments
                # where the worktree parrot.human is not first on sys.path).
                from parrot.human import get_default_human_manager as _get_manager  # noqa: PLC0415
                from parrot.human.suspended_store import SuspendedExecution, SuspendedExecutionStore  # noqa: PLC0415

                hitl_manager = _get_manager()
                if hitl_manager is not None and interaction_id:
                    # 1. Build and persist the SuspendedExecution blob.
                    redis_client = await hitl_manager._get_redis()
                    sus_store = SuspendedExecutionStore(redis_client)
                    suspended = SuspendedExecution(
                        interaction_id=interaction_id,
                        session_id=session_id or "",
                        user_id=user_id or "",
                        tenant_id=tenant,
                        agent_name=_agent_name,
                        tool_call_id=exc.tool_call_id or "",
                        messages=exc.messages or [],
                        dataset_context=dataset_context,
                        bot_name=agent.name if agent else None,
                    )
                    # 2. Rehydrate the HumanInteraction for type/options/schema.
                    interaction_obj = await hitl_manager._load_interaction(interaction_id)
                    ttl = _DEFAULT_HITL_SUSPEND_TTL  # default fallback (2h + 60s)
                    if interaction_obj is not None:
                        ttl = hitl_manager._compute_ttl(interaction_obj)
                        interaction_type_str = interaction_obj.interaction_type.value
                        question = interaction_obj.question
                        context = interaction_obj.context
                        if interaction_obj.options:
                            options = [
                                o.model_dump() if hasattr(o, "model_dump") else dict(o) for o in interaction_obj.options
                            ]
                        form_schema = interaction_obj.form_schema
                        default_response = interaction_obj.default_response
                        import datetime as _dt

                        # Use the same TTL value already computed for Redis
                        # (which includes the 60s buffer and policy-chain logic)
                        # so the deadline is aligned with actual key expiry.
                        deadline = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=ttl)).isoformat()
                    await sus_store.save(suspended, ttl=ttl)
                    self.logger.info(
                        "AgentTalk: persisted SuspendedExecution %s (ttl=%ds)",
                        interaction_id,
                        ttl,
                    )
                    # The root interaction carries no attempt ID: read the dispatch mapping.
                    delivery_id = await hitl_manager.delivery_id_for(interaction_id)
                else:
                    self.logger.warning(
                        "AgentTalk: no HITL manager or interaction_id — " "PausedEnvelope will have minimal data"
                    )
            except Exception as inner_exc:
                self.logger.exception(
                    "AgentTalk: error persisting/rehydrating suspend state " "for interaction %s: %s",
                    interaction_id,
                    inner_exc,
                )
                # A broken PausedEnvelope (empty question, no options) would
                # leave the frontend in an irrecoverable state.  Return HTTP 500
                # so the client can surface a meaningful error.
                return web.json_response(
                    {
                        "status": "error",
                        "message": (
                            f"Failed to persist suspend state for interaction " f"{interaction_id}: {inner_exc}"
                        ),
                    },
                    status=500,
                )
            # 3. Build and return the PausedEnvelope.
            #    turn_id == interaction_id (OQ-1: shared correlation contract).
            paused = PausedEnvelope(
                turn_id=interaction_id,
                interaction_id=interaction_id,
                interaction_type=interaction_type_str,
                question=question,
                context=context,
                options=options,
                form_schema=form_schema,
                default_response=default_response,
                deadline=deadline,
                source_agent=_agent_name or None,
                delivery_id=delivery_id,
            )
            # Build the paused response before finishing the active recorder as
            # paused, so the outer _run_agent_request finish() stays an idempotent
            # no-op and never reclassifies this 200 as a success.
            paused_response = web.json_response(paused.model_dump(), status=200)
            recorder = current_turn_recorder()
            if recorder is not None:
                recorder.finish("paused")
            return paused_response
        except Exception as exc:
            turn_error = exc
            public = self._public_error_response(exc)
            if public is None:
                raise
            return public
        except BaseException as exc:  # cancellation must reach turn_scope too
            turn_error = exc
            raise
        finally:
            # Restore agent's original tool_manager
            if user_tool_manager is not None:
                agent.tool_manager = original_tool_manager
                agent.enable_tools = original_enable_tools
                with contextlib.suppress(Exception):
                    agent.sync_tools()
                self.logger.debug(
                    "Restored agent '%s' original tool_manager.",
                    agent.name,
                )
            # The session DatasetManager needs no restore here: its scope on turn_scope unbinds it below.
            # Restore WebSearchAgent flags
            for key, original_value in _ws_originals.items():
                setattr(agent, key, original_value)
            # FEAT-146: Reset the current_web_session ContextVar
            try:
                reset_current_web_session(_hitl_token)
            finally:
                await turn_scope.__aexit__(
                    None if turn_error is None else type(turn_error),
                    turn_error,
                    None if turn_error is None else turn_error.__traceback__,
                )
        response_time_ms = int((time.perf_counter() - start_time) * 1000)

        # Notify WebSocket channel if requested
        if ws_channel_id:
            await self._notify_ws_channel(
                ws_channel_id,
                message_id=getattr(response, "turn_id", None) if response else None,
                session_id=session_id or getattr(response, "session_id", None),
            )

        # FEAT-242: non-streaming path — speak the full reply through an active
        # avatar session in the background (the streaming path speaks
        # per-sentence in _handle_stream_response). Best-effort; never blocks
        # or fails the text reply.
        if response is not None:
            await self._speak_text_to_avatar(session_id, getattr(response, "response", None) or "")

        if upload_errors and response is not None:
            meta = getattr(response, "metadata", None)
            if isinstance(meta, dict):
                meta["upload_errors"] = upload_errors
            elif meta is None and hasattr(response, "metadata"):
                response.metadata = {"upload_errors": upload_errors}

        if turn_auth is not None:
            payload, retry_safe = turn_auth
            envelope = AuthRequiredEnvelope(**payload.model_dump(), retry_safe=retry_safe)
            return web.json_response(envelope.model_dump(), status=200)

        # Return formatted response
        return self._format_response(
            response,
            output_format,
            format_kwargs,
            user_id=user_id,
            user_session=user_session,
            response_time_ms=response_time_ms if response else None,
            agent_name=agent.name,
            session_id=session_id,
            client_message_id=client_message_id,
            tenant=tenant,
        )

    async def _restrict_configured_tools(self, tool_manager: Optional[ToolManager]) -> None:
        """Apply the ``tool:execute`` grants to the manager a PATCH is about to expose.

        Args:
            tool_manager: Effective session ToolManager, or ``None`` when nothing was configured.

        Raises:
            web.HTTPException: The request may not be evaluated (see ``_filter_tools_for_user``).
        """
        if isinstance(tool_manager, ToolManager):
            await self._filter_tools_for_user(tool_manager)

    async def patch(self):
        """
        PATCH /api/v1/agents/chat/{agent_id} — configure dataset contexts and tools.

        A body containing only dataset-context keys uses the ``agent:chat``
        PBAC action. Tool configuration, mixed, and refresh requests use
        ``agent:configure``. If PBAC is not configured, access is allowed.

        Tool configuration request body::

            {
                "tools": [...],
                "mcp_servers": [
                    {
                        "name": "weather_api",
                        "url": "https://api.example.com/mcp"
                    }
                ]
            }

        MCP descriptors live in the authenticated session. For servers requiring
        credentials, supply only the name registered by the host. An empty list
        clears the session servers. Each POST reauthorizes and reconnects them.

        Dataset-context keys are ``dataset_context`` and ``query_slugs``. If
        no recognized configuration keys are present, the existing
        ``refresh_data`` logic runs.
        """
        agent_name = self.request.match_info.get("agent_id", None)
        if not agent_name:
            return self.error("Missing Agent Name.", status=400)

        try:
            data = await self.request.json()
        except Exception:
            data = {}
        # A non-object body carries no configuration keys; it is left as sent for the refresh branch.
        keys = data if isinstance(data, dict) else {}
        has_tool_config = any(key in keys for key in ("tools", "mcp_servers", "tool_config"))
        has_dataset_context = any(key in keys for key in ("dataset_context", "query_slugs"))

        # PBAC agent access guard — chat for dataset-only requests, configure otherwise
        pbac_denied = await self._check_pbac_agent_access(
            agent_id=agent_name,
            action="agent:chat" if has_dataset_context and not has_tool_config else "agent:configure",
        )
        if pbac_denied is not None:
            return pbac_denied

        manager: BotManager = self.request.app.get("bot_manager")
        if not manager:
            return self.json_response({"error": "BotManager is not installed."}, status=500)

        try:
            agent: AbstractBot = await manager.get_bot(agent_name)
            if not agent:
                return self.error(f"Agent '{agent_name}' not found.", status=404)
        except Exception as e:
            self.logger.error("Error retrieving agent %s: %s", agent_name, e)
            return self.error(f"Error retrieving agent: {e}", status=500)

        # --- Dataset context branch (FEAT-949) ---
        dataset_request: Optional[DatasetContextRequest] = None
        if has_dataset_context:
            request_session = None
            with contextlib.suppress(AttributeError):
                request_session = getattr(self.request, "session", None) or await get_session(self.request)
            validated = self._validate_dataset_context(agent, data, request_session)
            if isinstance(validated, web.Response):
                return validated
            dataset_request = validated
            if not has_tool_config:
                dataset_result = await self._setup_dataset_context(agent, dataset_request, request_session)
                if isinstance(dataset_result, web.Response):
                    return dataset_result
                return self.json_response(dataset_result, status=200)

        # --- Tool / MCP configuration branch ---
        if has_tool_config:
            request_session = None
            with contextlib.suppress(AttributeError):
                request_session = getattr(self.request, "session", None) or await get_session(self.request)

            self._pending_mcp_changes: dict[str, Any] | None = None
            result = await self._setup_agent_tools(agent, data, request_session)
            if isinstance(result, web.Response):
                return result

            # Build summary for the response
            tool_manager = result
            summary: Dict[str, Any] = {
                "agent": agent_name,
                "message": "Tool configuration saved to session.",
                "session_key": f"{agent_tooling_ref(agent)}_tool_manager",
            }
            if isinstance(tool_manager, ToolManager):
                summary["tools"] = self._configured_tool_names
                summary["tool_count"] = len(summary["tools"])
            with contextlib.ExitStack() as rollback:
                if dataset_request is not None:
                    if self._pending_mcp_changes is not None:
                        rollback.callback(self.user_objects_handler.dataset_rollback(request_session, agent.name))
                    dataset_result = await self._setup_dataset_context(agent, dataset_request, request_session)
                    if isinstance(dataset_result, web.Response):
                        return dataset_result
                    summary.update(
                        {key: value for key, value in dataset_result.items() if key not in ("agent", "message")}
                    )

                response = self.json_response(summary, status=200)
                if self._pending_mcp_changes is not None:
                    await session_mcp.save_changes(self.request, response, request_session, self._pending_mcp_changes)
                rollback.pop_all()
            return response

        # --- Refresh data branch (original behaviour) ---
        try:
            if not hasattr(agent, "refresh_data") or not callable(agent.refresh_data):
                return self.json_response({"message": "Agent doesn't have 'Refresh' method."}, status=200)

            result = await agent.refresh_data()

            if not result:
                return web.Response(status=204)

            response_data = {}
            if isinstance(result, dict):
                for name, df in result.items():
                    if hasattr(df, "shape"):
                        response_data[name] = {"rows": df.shape[0], "columns": df.shape[1]}
                    else:
                        response_data[name] = "Refreshed"

            return self.json_response(
                {"message": "Agent data refreshed successfully.", "refreshed_data": response_data}, status=200
            )
        except Exception as e:
            self.logger.error("Error refreshing agent %s: %s", agent_name, e)
            return self.error(f"Error refreshing agent: {e}", status=500)

    async def put(self):
        """
        PUT /api/v1/agents/chat/{agent_id}

        Uploads data (Excel) or adds queries (slug) to the agent.
        """
        agent_name = self.request.match_info.get("agent_id", None)
        if not agent_name:
            return self.error("Missing Agent Name.", status=400)

        # Uploading data or queries changes the shared agent.
        pbac_denied = await self._check_pbac_agent_access(agent_id=agent_name, action="agent:configure")
        if pbac_denied is not None:
            return pbac_denied

        manager: BotManager = self.request.app.get("bot_manager")
        if not manager:
            return self.json_response({"error": "BotManager is not installed."}, status=500)

        try:
            agent: AbstractBot = await manager.get_bot(agent_name)
            if not agent:
                return self.error(f"Agent '{agent_name}' not found.", status=404)

            # Check if request is multipart (file upload)
            if self.request.content_type.startswith("multipart/"):
                reader = await self.request.multipart()
                file_field = await reader.next()

                if not file_field:
                    return self.error("No file provided.", status=400)

                filename = file_field.filename
                if not filename.endswith((".xlsx", ".xls")):
                    return self.error("Only Excel files (.xlsx, .xls) are allowed.", status=400)

                # Save temp file
                with tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(filename)[1]) as tmp:
                    while True:
                        chunk = await file_field.read_chunk()
                        if not chunk:
                            break
                        tmp.write(chunk)
                    tmp_path = tmp.name

                try:
                    # Read Excel
                    df = pd.read_excel(tmp_path)

                    # Check method
                    if not hasattr(agent, "add_dataframe") or not callable(agent.add_dataframe):
                        return self.error("Agent does not support adding dataframes.", status=400)

                    # Add to agent
                    await agent.add_dataframe(df)

                    return self.json_response(
                        {"message": f"Successfully uploaded {filename}", "rows": len(df)}, status=202
                    )
                except Exception as e:
                    self.logger.error("Error processing excel upload: %s", e)
                    return self.error(f"Failed to process file: {str(e)}", status=500)
                finally:
                    if await asyncio.to_thread(os.path.exists, tmp_path):
                        await asyncio.to_thread(os.unlink, tmp_path)

            else:
                # JSON/Form data for Query Slug
                try:
                    data = await self.request.json()
                except Exception:
                    data = await self.request.post()

                slug = data.get("slug")
                if not slug:
                    return self.error("Missing 'slug' in payload.", status=400)

                if not hasattr(agent, "add_query") or not callable(agent.add_query):
                    return self.error("Agent does not support adding queries.", status=400)

                await agent.add_query(slug)
                return self.json_response({"message": f"Successfully added query slug: {slug}"}, status=202)

        except Exception as e:
            self.logger.error("Error in PUT %s: %s", agent_name, e, exc_info=True)
            return self.error(f"Operation failed: {str(e)}", status=400)

    async def get(self):
        """
        GET /api/v1/agents/chat/

        Returns information about the AgentTalk endpoint.
        """
        method_name = self.request.match_info.get("method_name", None)
        if method_name == "debug":
            agent_name = self.request.match_info.get("agent_id", None)
            if not agent_name:
                return self.error("Missing Agent Name for debug.", status=400)
            pbac_denied = await self._check_pbac_agent_access(agent_id=agent_name, action="agent:configure")
            if pbac_denied is not None:
                return pbac_denied
            manager = self.request.app.get("bot_manager")
            if not manager:
                return self.json_response({"error": "BotManager is not installed."}, status=500)
            try:
                agent: AbstractBot = await manager.get_bot(agent_name)
                if not agent:
                    return self.error(f"Agent '{agent_name}' not found.", status=404)
            except Exception as e:
                self.logger.error("Error retrieving agent %s: %s", agent_name, e)
                return self.error(f"Error retrieving agent: {e}", status=500)
            debug_info = await self.debug_agent(agent)
            return self.json_response(debug_info)

        if method_name == "mcp_servers":
            agent_name = self.request.match_info.get("agent_id", None)
            if not agent_name:
                return self.error("Missing Agent Name.", status=400)
            pbac_denied = await self._check_pbac_agent_access(agent_id=agent_name, action="agent:chat")
            if pbac_denied is not None:
                return pbac_denied

            request_session = getattr(self.request, "session", None) or await get_session(self.request)
            user_id = resolve_user_id(self.request, request_session)
            manager = self.request.app.get("bot_manager")
            agent = await manager.get_bot(agent_name) if manager is not None else None
            if agent is None:
                return self.error("Agent not found.", status=404)
            key, tenant = await self._mcp_scope(request_session, agent, user_id)
            descriptors = session_mcp.read_servers(request_session, key)
            configs = await self._authorized_mcp_servers(agent, descriptors, tenant, user_id) if descriptors else []
            mcp_servers_list = [{"name": cfg["name"], "connected": False} for cfg in configs]

            return self.json_response(
                {
                    "agent": agent_name,
                    "mcp_servers": mcp_servers_list,
                }
            )

        return self.json_response(
            {
                "message": "AgentTalk - Universal Agent Conversation Interface",
                "version": "1.0",
                "usage": {
                    "method": "POST",
                    "endpoint": "/api/v1/agents/chat/",
                    "required_fields": ["agent_name", "query"],
                    "optional_fields": [
                        "session_id",
                        "user_id",
                        "output_mode",
                        "format_kwargs",
                        "mcp_servers",
                        "ask_kwargs",
                    ],
                    "output_modes": ["json", "html", "markdown", "terminal", "default"],
                },
            }
        )

    async def _maybe_start_avatar_speaker(self, session_id: Optional[str]) -> Optional[Any]:
        """Return an entered ``AvatarTurnSpeaker`` if an avatar session is live.

        Looks up an active avatar session (created by
        ``POST /api/v1/agents/avatar/{agent}/start``) for ``session_id`` and the
        shared voice provider on the app.  When both are present, opens an
        :class:`AvatarTurnSpeaker` that streams this turn's reply to the avatar.

        Returns ``None`` (and incurs zero overhead) for ordinary chat, when the
        avatar stack is not installed, or if the speaker fails to start —
        avatar speech is strictly best-effort and never breaks the text reply.

        Args:
            session_id: The AgentChat session ID (shared with the avatar
                ``/start`` call and the LiveKit room).

        Returns:
            An entered ``AvatarTurnSpeaker`` ready for ``feed()``/``finish()``,
            or ``None``.
        """
        if not session_id:
            return None
        app = self.request.app
        record = (app.get("avatar_sessions") or {}).get(session_id)
        if not record:
            return None
        provider = app.get("avatar_voice_provider")
        handle = record.get("handle") if isinstance(record, dict) else None
        # FEAT-256 avatar-OFF sessions store a direct-audio RoomAudioPublisher
        # under "publisher" (no LiveAvatar handle) — route the reply into the
        # LiveKit room track instead of the LiveAvatar WS.
        publisher = record.get("publisher") if isinstance(record, dict) else None
        if provider is None or (handle is None and publisher is None):
            return None
        try:
            from parrot.integrations.liveavatar import AvatarTurnSpeaker

            speaker = AvatarTurnSpeaker(handle, provider.synthesize_pcm, room_publisher=publisher)
            await speaker.__aenter__()
            self.logger.info(
                "AgentTalk: streaming reply to active avatar session %s",
                session_id,
            )
            return speaker
        except Exception:  # noqa: BLE001 - avatar speech is best-effort
            self.logger.warning(
                "AgentTalk: could not start avatar speaker for session %s; " "continuing text-only.",
                session_id,
                exc_info=True,
            )
            return None

    async def _speak_text_to_avatar(self, session_id: Optional[str], text: str) -> None:
        """Speak a full reply through an active avatar session (non-stream path).

        Opens an :class:`AvatarTurnSpeaker` for an active session, feeds the
        whole reply (the flattener segments it into sentences) and lets the
        speaker synthesize/push the audio **in the background** so the HTTP JSON
        reply returns immediately.  A no-op when no avatar session is active.

        Args:
            session_id: The AgentChat session ID (shared with the avatar).
            text: The full speakable reply (``AIMessage.response``).
        """
        if not text or not text.strip():
            return
        speaker = await self._maybe_start_avatar_speaker(session_id)
        if speaker is None:
            return

        async def _run() -> None:
            try:
                speaker.feed(text)
                await speaker.finish()
            except Exception:  # noqa: BLE001 - avatar speech is best-effort
                self.logger.warning(
                    "Avatar full-text speak failed for session %s",
                    session_id,
                    exc_info=True,
                )
            finally:
                await speaker.aclose()

        task = asyncio.get_running_loop().create_task(_run())
        # Surface unexpected failures instead of swallowing them on GC.
        task.add_done_callback(
            lambda t: (
                self.logger.warning(
                    "Avatar speak task errored for session %s: %s",
                    session_id,
                    t.exception(),
                )
                if not t.cancelled() and t.exception()
                else None
            )
        )

    async def _push_voice_answer_audio(self, session_id: Optional[str], speaker: Any) -> None:
        """Push the turn's synthesized audio to the front for replay (play button).

        Reuses the exact PCM the speaker already generated for the room/avatar
        (no re-synthesis), WAV-wraps it (24 kHz mono 16-bit) and sends it on the
        session's WS channel as ``voice_answer_audio``. Strictly best-effort.
        """
        if not session_id:
            return
        try:
            pcm = speaker.collected_pcm()
            if not pcm:
                self.logger.info(
                    "voice_answer_audio: no PCM collected for session %s " "(nothing to replay)",
                    session_id,
                )
                return
            ws_manager = self.request.app.get("user_socket_manager")
            if ws_manager is None:
                self.logger.warning(
                    "voice_answer_audio: no user_socket_manager — cannot push " "replay audio for session %s",
                    session_id,
                )
                return
            import io
            import wave

            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(pcm)
            wav_bytes = buf.getvalue()
            # A multi-MB WAV is far too large for a single WebSocket frame, so
            # store it on the session and let the browser fetch it over HTTP
            # (GET .../voice-answer). The WS only carries a tiny "ready" ping.
            sessions = self.request.app.get("avatar_sessions") or {}
            rec = sessions.get(session_id)
            if isinstance(rec, dict):
                rec["last_answer_wav"] = wav_bytes
            self.logger.info(
                "voice_answer_audio: stored %d-byte WAV for session %s; notifying",
                len(wav_bytes),
                session_id,
            )
            await ws_manager.notify_channel(
                session_id,
                {"type": "voice_answer_audio", "session_id": session_id},
            )
        except Exception:  # noqa: BLE001 - replay audio is best-effort
            self.logger.warning(
                "Could not push voice answer audio for session %s",
                session_id,
                exc_info=True,
            )

    def _detach_avatar_finish(self, speaker: Any, agent_name: str, session_id: Optional[str] = None) -> None:
        """Drain + close an avatar speaker in the background (FEAT-242).

        The text + metadata are already on the wire by the time the stream
        ends, so flushing the avatar's trailing audio MUST NOT gate the HTTP
        response.  ``finish()`` waits for the per-sentence synthesis/send
        consumer to drain (each ``send_audio_frame`` can wait on the avatar
        "connected" gate), which is exactly the work that previously wedged
        the request.  We hand it to a detached task so ``write_eof`` returns
        immediately; avatar speech stays strictly best-effort.

        Args:
            speaker: The entered ``AvatarTurnSpeaker`` to flush and close.
            agent_name: Agent name, for log context only.
        """

        async def _run() -> None:
            try:
                await speaker.finish()
                # Reuse the audio we just synthesized → front replay (play button).
                await self._push_voice_answer_audio(session_id, speaker)
            except Exception:  # noqa: BLE001 - avatar speech is best-effort
                self.logger.warning(
                    "Avatar speak finish failed for agent '%s'",
                    agent_name,
                    exc_info=True,
                )
            finally:
                await speaker.aclose()

        task = asyncio.get_running_loop().create_task(_run())
        task.add_done_callback(
            lambda t: (
                self.logger.warning(
                    "Avatar finish task errored for agent '%s': %s",
                    agent_name,
                    t.exception(),
                )
                if not t.cancelled() and t.exception()
                else None
            )
        )

    async def _maybe_publish_bifurcated_output(
        self,
        ai_message: Any,
        session_id: str,
        turn_id: Optional[str],
    ) -> None:
        """Publish structured output via the Redis transport for Mode B bifurcation.

        Thin delegating wrapper around ``avatar_fullmode.publish_bifurcated_
        output`` — the shared implementation (code-review follow-up on
        FEAT-247) also used directly by the OpenAI-compat endpoint
        (``handlers/openai_compat.py``), so the bifurcation logic lives in
        exactly one place. Kept as an instance method here (rather than
        inlining the import at each call site) purely for call-site
        compatibility with existing callers/tests
        (``tests/handlers/test_fullmode_bifurcation.py``).

        Best-effort — any import or publish error is logged and swallowed so it
        never breaks the text reply path.

        Args:
            ai_message: The final ``AIMessage`` from the turn.
            session_id: The conversation ID (Redis channel key).
            turn_id: Optional turn identifier for deduplication.
        """
        from parrot.handlers.avatar_fullmode import publish_bifurcated_output

        await publish_bifurcated_output(
            self.request,
            self.logger,
            ai_message,
            session_id,
            turn_id,
        )

    @staticmethod
    def _cancel_suggestions_task(ai_message: Optional[AIMessage]) -> None:
        """FEAT-752 rev 0.3: never leak a running chip LLM call when the stream is cancelled or fails."""
        task = getattr(ai_message, "_suggestions_task", None)
        if task is not None and not task.done():
            task.cancel()

    def _retry_safe(self, *, auth_requirements: int, reported_tool_calls: int) -> bool:
        """Return server-authored retry safety from the active turn tracker."""
        tracker = current_turn_tracker()
        return tracker is not None and tracker.retry_safe(
            auth_requirements=auth_requirements,
            reported_tool_calls=reported_tool_calls,
        )

    def _turn_auth_requirement(self, ai_message: Optional[AIMessage]) -> Optional[tuple]:
        """Return the first collected auth payload and this turn's retry safety."""
        pending = getattr(self, "_turn_auth_pending", None) or []
        payload = _auth_required_from(pending)
        if payload is None:
            return None
        reported_tool_calls = len(getattr(ai_message, "tool_calls", None) or [])
        return payload, self._retry_safe(
            auth_requirements=len(pending),
            reported_tool_calls=reported_tool_calls,
        )

    async def _write_auth_required_trailer(
        self, stream_resp: web.StreamResponse, ai_message: AIMessage, *, sse: bool = False
    ) -> None:
        """Write the collected auth payload after a streaming response envelope.

        ``sse=False`` writes the unchanged NUL-prefixed JSON trailer; ``sse=True`` writes the same
        trailer dictionary in an ``auth_required`` SSE frame. Both modes are best-effort.
        """
        auth = self._turn_auth_requirement(ai_message)
        if auth is None:
            return
        payload, retry_safe = auth
        trailer = {
            "auth_required": payload.model_dump(mode="json"),
            "turn_id": str(getattr(ai_message, "turn_id", "") or ""),
            "retry_safe": bool(retry_safe),
        }
        try:
            frame = _sse_frame("auth_required", trailer) if sse else b"\n\x00" + json_encoder(trailer).encode("utf-8")
            await stream_resp.write(frame)
            await stream_resp.drain()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - auth trailer is best-effort
            self.logger.warning("Auth-required trailer skipped: %s", exc)

    async def _write_suggestions_trailer(
        self, stream_resp: web.StreamResponse, bot: Any, ai_message: AIMessage, *, sse: bool = False
    ) -> None:
        """FEAT-752 rev 0.3: await the deferred chip task and write ``\\n\\x00{"suggestions", "turn_id"}``.

        Writes nothing when there is no task, it times out/fails, or the list is empty. Never raises
        (client cancellation excepted: that propagates so the caller can cancel the task).
        ``sse=True`` writes the same trailer dictionary in a ``suggestions`` SSE frame.
        """
        task = getattr(ai_message, "_suggestions_task", None)
        if task is None:
            return
        timeout = float(getattr(bot, "suggestion_timeout_s", 4.0)) + 1.0
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except Exception as exc:  # noqa: BLE001 — chips are best-effort
            task.cancel()
            self.logger.warning("Suggestions trailer skipped: %s", exc)
            return
        payload = _suggestions_payload(ai_message)
        if payload is None:
            return
        trailer = {"suggestions": payload, "turn_id": str(getattr(ai_message, "turn_id", "") or "")}
        frame = _sse_frame("suggestions", trailer) if sse else b"\n\x00" + json_encoder(trailer).encode("utf-8")
        await stream_resp.write(frame)
        await stream_resp.drain()

    async def _handle_stream_response(
        self,
        bot: AbstractBot,
        query: str,
        session_id: Optional[str],
        user_id: Optional[str],
        search_type: str,
        return_sources: bool,
        use_vector_context: bool,
        use_conversation_history: bool,
        output_mode: OutputMode,
        format_kwargs: Dict[str, Any],
        llm: Optional[Any],
        agent_name: str = "",
        client_message_id: Optional[str] = None,
        avatar_bifurcate: bool = False,
        suggestions_trailer: bool = False,
        tenant: Optional[str] = None,
        sse: bool = False,
        tool_gate: ToolGate | None = None,
        **kwargs,
    ) -> web.StreamResponse:
        """Stream the bot response as chunked ``text/plain`` or Server-Sent Events.

        ``sse=False`` preserves the ``chunked-aimessage`` headers, bytes and order. ``sse=True``
        writes ``text/event-stream`` frames in this order: ``chunk``* → ``message`` → optional
        ``auth_required`` → optional ``suggestions`` → ``done``. A failure writes one generic
        ``error`` frame with the turn ID and no ``done``; exception text is logged only. In SSE mode
        the handler passes ``client_message_id or str(uuid.uuid4())`` to ``ask_stream`` as the turn ID.

        When ``avatar_bifurcate=True`` and a FULL mode avatar session is active
        for ``session_id``, structured outputs (``is_structured``, ``data``,
        ``code``, ``tool_calls``) in the final ``AIMessage`` are published as a
        ``StructuredOutputMessage`` via the Redis transport so they reach the
        browser's ``/ws/userinfo`` channel regardless of which gunicorn worker
        holds the WebSocket connection.  ``avatar_bifurcate`` is a no-op for
        non-streaming callers (``bot.ask`` path) — FULL mode always streams.
        """
        stream_headers = {
            "Content-Type": "text/plain; charset=utf-8",
            "Transfer-Encoding": "chunked",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Parrot-Stream": "chunked-aimessage",
            "X-Accel-Buffering": "no",
        }
        if suggestions_trailer:
            # FEAT-752 rev 0.3: opt-in framing — the literal above stays the public default.
            stream_headers["X-Parrot-Stream"] = "chunked-aimessage+suggestions"
        if sse:
            # FEAT-952: opt-in SSE framing — the chunked literal above stays the public default.
            stream_headers.pop("Transfer-Encoding", None)
            stream_headers["Content-Type"] = "text/event-stream"
            stream_headers["X-Parrot-Stream"] = "sse"
        stream_resp = web.StreamResponse(status=200, reason="OK", headers=stream_headers)
        await stream_resp.prepare(self.request)
        # FEAT-1057: the handler owns the AgentTalk recorder. Mark the first user-visible
        # content chunk once; empty streams and error/metadata frames record nothing.
        from parrot.observability.turn import current_turn_recorder

        turn_recorder = current_turn_recorder()
        start_time = time.perf_counter()
        ai_message: Optional[AIMessage] = None
        # FEAT-242 Phase A: if an avatar session is active for this session_id,
        # speak the streamed reply through it. Returns None (zero overhead) for
        # ordinary chat. feed() is non-blocking — synthesis happens in a
        # background task so the text stream is never stalled by TTS.
        avatar_speaker = await self._maybe_start_avatar_speaker(session_id)
        # FEAT-952: the SSE error frame and tool-event scope require a handler-owned turn ID.
        stream_turn_id = (client_message_id or str(uuid.uuid4())) if sse else client_message_id
        # FEAT-973 M4: set when a chunk write fails with a connection error on an opted-in agent.
        client_gone = False
        detach = asyncio.Event() if sse else None
        try:
            async with (
                _sse_tool_events(
                    stream_resp, stream_turn_id, transport=getattr(self.request, "transport", None), detach=detach
                )
                if sse
                else contextlib.nullcontext()
            ) as flush_tool_events:
                async for chunk in bot.ask_stream(
                    question=query,
                    session_id=session_id,
                    user_id=user_id,
                    search_type=search_type,
                    return_sources=return_sources,
                    use_vector_context=use_vector_context,
                    use_conversation_history=use_conversation_history,
                    output_mode=output_mode,
                    turn_id=stream_turn_id,
                    llm=llm,
                    tenant=tenant,
                    defer_suggestions=suggestions_trailer,
                    **kwargs,
                ):
                    if tool_gate is not None and tool_gate.denial is not None:
                        raise tool_gate.denial
                    if isinstance(chunk, AIMessage):
                        ai_message = chunk
                    else:
                        if client_gone:
                            continue
                        try:
                            if sse:
                                await stream_resp.write(_sse_frame("chunk", {"text": chunk}))
                            else:
                                await stream_resp.write(chunk.encode("utf-8"))
                            await stream_resp.drain()
                            if turn_recorder is not None and isinstance(chunk, str) and chunk:
                                turn_recorder.mark_first_chunk()
                        except ConnectionError:
                            if not getattr(bot, "finish_turn_on_disconnect", False):
                                raise
                            client_gone = True
                            if detach is not None:
                                detach.set()
                            self.logger.info(
                                "AgentTalk client left agent '%s' turn %s; finishing the turn without writing",
                                agent_name,
                                stream_turn_id,
                            )
                            continue
                        if avatar_speaker is not None:
                            avatar_speaker.feed(chunk)
                if tool_gate is not None and tool_gate.denial is not None:
                    raise tool_gate.denial
                if flush_tool_events is not None:
                    # FEAT-952: every tool_event precedes the message frame (AC11).
                    await flush_tool_events()

            if client_gone:
                # Nobody is left to receive the chips: cancel the deferred task and reap it.
                self._cancel_suggestions_task(ai_message)
                _suggestions_task = getattr(ai_message, "_suggestions_task", None)
                if _suggestions_task is not None:
                    await asyncio.gather(_suggestions_task, return_exceptions=True)

            response_time_ms = int((time.perf_counter() - start_time) * 1000)

            if ai_message is not None and not client_gone:
                envelope = {
                    "input": ai_message.input,
                    "output": ai_message.response or str(ai_message.output),
                    "metadata": {
                        "model": getattr(ai_message, "model", None),
                        "provider": getattr(ai_message, "provider", None),
                        "session_id": str(getattr(ai_message, "session_id", "") or ""),
                        "turn_id": str(getattr(ai_message, "turn_id", "") or ""),
                        "user_id": (str(ai_message.user_id) if ai_message.user_id is not None else None),
                        "response_time": response_time_ms,
                        "usage": (ai_message.usage.model_dump() if ai_message.usage is not None else None),
                        "finish_reason": getattr(ai_message, "finish_reason", None),
                        "stop_reason": getattr(ai_message, "stop_reason", None),
                    },
                    "sources": (
                        [s if isinstance(s, dict) else s.to_dict() for s in getattr(ai_message, "source_documents", [])]
                        if format_kwargs.get("include_sources", True)
                        else []
                    ),
                    "tool_calls": (
                        [
                            {
                                "name": getattr(t, "name", "unknown"),
                                "status": getattr(t, "status", "completed"),
                                "output": getattr(t, "output", None),
                                "arguments": getattr(t, "arguments", None),
                            }
                            for t in getattr(ai_message, "tool_calls", [])
                        ]
                        if format_kwargs.get("include_tool_calls", True)
                        else []
                    ),
                }
                # FEAT-273: envelope-complete per output — carry the A2UI envelope in
                # the final stream dict only (defensive getattr for legacy messages).
                # FEAT-470: the envelope is the v1.0 sobre (dict, e.g.
                # {"version": "v1.0", "createSurface": {...}}) or a list of sobres;
                # this handler is envelope-agnostic and forwards it verbatim — v1.0-ness
                # is guaranteed upstream by parrot.outputs.a2ui.emission.finalize_a2ui_response.
                # FEAT-970: carry AIMessage.data in the final envelope (both framings).
                _data_payload, _data_omitted = _stream_data_payload(ai_message)
                if _data_payload is not None:
                    envelope["data"] = _data_payload
                if _data_omitted is not None:
                    envelope["data_omitted"] = _data_omitted
                    self.logger.warning(
                        "AgentTalk stream: data of type %s for agent %s turn %s is not serializable; omitted",
                        type(getattr(ai_message, "data", None)).__name__,
                        agent_name,
                        getattr(ai_message, "turn_id", None),
                    )
                a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)
                if a2ui_envelope is not None:
                    envelope["a2ui_envelope"] = a2ui_envelope
                _suggestions = _suggestions_payload(ai_message)
                if _suggestions is not None and not suggestions_trailer:
                    envelope["suggestions"] = _suggestions
                if sse:
                    await stream_resp.write(_sse_frame("message", envelope))
                else:
                    separator = b"\n\x00"
                    await stream_resp.write(separator + json_encoder(envelope).encode("utf-8"))
                await stream_resp.drain()
                await self._write_auth_required_trailer(stream_resp, ai_message, sse=sse)
                if suggestions_trailer:
                    await self._write_suggestions_trailer(stream_resp, bot, ai_message, sse=sse)

            # FEAT-249 Mode B: publish structured outputs via the Redis transport
            # when avatar_bifurcate is enabled and a FULL session is active.
            if avatar_bifurcate and ai_message is not None and session_id:
                await self._maybe_publish_bifurcated_output(
                    ai_message=ai_message,
                    session_id=session_id,
                    turn_id=client_message_id,
                )

            # Flush the final sentence and the avatar's playback buffer in the
            # BACKGROUND. Text + metadata are already on the wire; draining the
            # avatar audio must never gate write_eof (finish() waits on the
            # per-sentence consumer + the avatar "connected" gate, which is
            # what previously wedged the request). Hand off and clear the local
            # ref so the finally-block below does not also close it.
            if avatar_speaker is not None and not client_gone:
                self._detach_avatar_finish(avatar_speaker, agent_name, session_id)
                avatar_speaker = None

            if sse and not client_gone:
                await stream_resp.write(_sse_frame("done", {}))
                await stream_resp.drain()

        except asyncio.CancelledError:
            self.logger.info("Stream cancelled by client for agent '%s'.", agent_name)
            self._cancel_suggestions_task(ai_message)
        except Exception as e:
            self._cancel_suggestions_task(ai_message)
            public = _public_error(e)
            if public is not None:
                self.logger.warning(
                    "Public error in stream for agent '%s': %s (%s)", agent_name, public["code"], type(e).__name__
                )
            else:
                self.logger.error("Error in stream response for agent '%s': %s", agent_name, e, exc_info=True)
            try:
                if client_gone:
                    pass
                elif sse:
                    frame = (
                        {**public, "turn_id": stream_turn_id}
                        if public is not None
                        else {"error": "Internal streaming error", "turn_id": stream_turn_id}
                    )
                    await stream_resp.write(_sse_frame("error", frame))
                else:
                    error_payload = json_encoder(
                        public if public is not None else {"error": "Internal streaming error"}
                    )
                    await stream_resp.write(f"\n\x00{error_payload}".encode("utf-8"))
            except Exception:
                self.logger.warning("Unable to deliver stream error for agent '%s'", agent_name, exc_info=True)
        finally:
            if avatar_speaker is not None:
                await avatar_speaker.aclose()
            if not client_gone:
                try:
                    await stream_resp.write_eof()
                except Exception:
                    self.logger.warning("Unable to finish stream response for agent '%s'", agent_name, exc_info=True)
        return stream_resp

    def _format_response(
        self,
        response: Union[AIMessage, AgentResponse],
        output_format: str,
        format_kwargs: Dict[str, Any],
        user_id: str = None,
        user_session: str = None,
        response_time_ms: int = None,
        agent_name: str = None,
        session_id: str = None,
        client_message_id: str = None,
        tenant: Optional[str] = None,
    ) -> web.Response:
        """
        Format the response based on the requested output format.

        Args:
            response: AIMessage from agent
            output_format: Requested format
            format_kwargs: Additional formatting options
            response_time_ms: Response time in milliseconds (measured externally)

        Returns:
            web.Response with appropriate content type
        """

        if isinstance(response, AgentResponse):
            response = response.response

        # FEAT-273: A2UI mode — surface the declarative envelope in the JSON response.
        # FEAT-470: "a2ui_envelope" here is the v1.0 sobre (dict) or a list of sobres,
        # forwarded verbatim (envelope-agnostic) — v1.0-ness is guaranteed upstream by
        # parrot.outputs.a2ui.emission.finalize_a2ui_response.
        if getattr(response, "output_mode", None) == OutputMode.A2UI:
            # FEAT-527: dual-emit — when the A2UI surface originated from an
            # infographic render, the HTML sibling artifact rides along in
            # `metadata` so an HTML-only consumer can still iframe it.
            a2ui_metadata = dict(getattr(response, "metadata", None) or {})
            a2ui_metadata.update(
                {
                    "model": getattr(response, "model", None),
                    "provider": getattr(response, "provider", None),
                    "session_id": str(getattr(response, "session_id", "") or ""),
                    "turn_id": str(getattr(response, "turn_id", "") or ""),
                    "response_time": response_time_ms,
                }
            )
            a2ui_body = {
                "input": getattr(response, "input", None),
                "output": response.response or "",
                "output_mode": OutputMode.A2UI.value,
                "a2ui_envelope": getattr(response, "a2ui_envelope", None),
                "artifact_id": getattr(response, "artifact_id", None),
                "metadata": a2ui_metadata,
            }
            _suggestions = _suggestions_payload(response)
            if _suggestions is not None:
                a2ui_body["suggestions"] = _suggestions
            return self.json_response(a2ui_body)

        # FEAT-197: Infographic mode — return the documented JSON envelope
        # (or text/html for Accept: text/html / ?format=html requests).
        if getattr(response, "output_mode", None) == OutputMode.INFOGRAPHIC:
            return self._format_infographic_response(
                response=response,
                format_kwargs=format_kwargs,
                user_id=user_id,
                user_session=user_session,
                response_time_ms=response_time_ms,
                agent_name=agent_name,
                session_id=session_id,
                client_message_id=client_message_id,
            )

        output = response.output
        if output_format == "json":
            # Return structured JSON response
            if isinstance(output, pd.DataFrame):
                # Convert DataFrame to dict
                output = output.to_dict(orient="records")
            elif isinstance(output, Panel):
                # Extract text from Panel or stringify it to avoid serialization error
                # Ideally we want the raw content, but output might be just the visual container
                try:
                    # Try to get the renderable content if it's Syntax (JSON)
                    if hasattr(output.renderable, "code"):
                        output = output.renderable.code
                    else:
                        output = str(output.renderable) if hasattr(output, "renderable") else str(output)
                except Exception:
                    output = str(output)
            elif isinstance(output, BaseModel):
                # Preserve the full structured payload (e.g. QueryResponse from
                # DatabaseAgent) so the frontend can render dedicated artifacts.
                # Previously this branch collapsed the model to ``.explanation``
                # alone, throwing away ``.query``, ``.data``, etc.
                output = output.model_dump(mode="json")
            elif hasattr(output, "explanation"):
                output = output.explanation
            # Safety net: ensure output is JSON-serializable
            if not isinstance(output, (str, dict, list, int, float, bool, type(None))):
                # Use response.response (already serialized HTML) if available
                output = response.response if isinstance(response.response, str) else str(output)
            output_mode = response.output_mode or "json"
            usage = getattr(response, "usage", None)
            created_at = getattr(response, "created_at", None)
            obj_response = {
                "input": response.input,
                "output": output,
                "data": response.data,
                "response": response.response,
                "output_mode": output_mode,
                "code": str(response.code) if response.code else None,
                "metadata": {
                    "model": getattr(response, "model", None),
                    "provider": getattr(response, "provider", None),
                    "session_id": str(getattr(response, "session_id", "")),
                    "turn_id": str(getattr(response, "turn_id", "")),
                    "user_id": (
                        str(getattr(response, "user_id", ""))
                        if getattr(response, "user_id", None) is not None
                        else None
                    ),
                    "response_time": response_time_ms,
                    "usage": usage.model_dump() if usage is not None else None,
                    "finish_reason": getattr(response, "finish_reason", None),
                    "stop_reason": getattr(response, "stop_reason", None),
                    "created_at": created_at.isoformat() if created_at is not None else None,
                },
                "sources": (
                    [
                        source if isinstance(source, dict) else source.to_dict()
                        for source in getattr(response, "source_documents", [])
                    ]
                    if format_kwargs.get("include_sources", True)
                    else []
                ),
                "tool_calls": (
                    [
                        {
                            "name": getattr(tool, "name", "unknown"),
                            "status": getattr(tool, "status", "completed"),
                            "output": getattr(tool, "output", None),
                            "arguments": getattr(tool, "arguments", None),
                        }
                        for tool in getattr(response, "tool_calls", [])
                    ]
                    if format_kwargs.get("include_tool_calls", True)
                    else []
                ),
            }
            # FEAT-473 (G9): widen the a2ui_envelope passthrough beyond the
            # OutputMode.A2UI-only gate above — include it whenever the
            # response carries one (e.g. STRUCTURED_CHART/TABLE/MAP dual-emit,
            # TASK-2563), mirroring the stream path (already ungated).
            _a2ui_envelope = getattr(response, "a2ui_envelope", None)
            if _a2ui_envelope is not None:
                obj_response["a2ui_envelope"] = _a2ui_envelope
            _suggestions = _suggestions_payload(response)
            if _suggestions is not None:
                obj_response["suggestions"] = _suggestions
            # self.logger.debug('Agent response: %s', obj_response)

            # FEAT-103: Auto-save data artifact if response includes structured data.
            # FEAT-224 (G5): Extended to recognise structured_* modes and persist the
            # artifact definition (the presentation config), not response.data (the rows).
            try:
                artifact_store = self.request.app.get("artifact_store")
                if artifact_store and user_id and session_id:
                    from datetime import datetime as _dt, timezone as _tz
                    from parrot.storage.models import (  # noqa: E501 pylint: disable=import-outside-toplevel
                        Artifact,
                        ArtifactType,
                        ArtifactCreator,
                    )
                    import uuid as _uuid

                    # Legacy type map (chart / dataframe / export — rows path).
                    _legacy_type_map = {
                        "chart": ArtifactType.CHART,
                        "dataframe": ArtifactType.DATAFRAME,
                        "export": ArtifactType.EXPORT,
                    }
                    # FEAT-224: structured_* type map (config path).
                    _structured_type_map = {
                        "structured_chart": ArtifactType.CHART,
                        "structured_map": ArtifactType.MAP,
                        "structured_table": ArtifactType.TABLE,
                    }
                    _type_map = {**_legacy_type_map, **_structured_type_map}

                    _is_structured = output_mode in _structured_type_map
                    _is_legacy = output_mode in _legacy_type_map and response.data is not None

                    if _is_structured and getattr(response, "artifacts", None):
                        # FEAT-224 path: persist the envelope definition (config),
                        # not response.data (rows), and reuse the agent-minted id.
                        _env = next(
                            (a for a in response.artifacts if a.get("definition")),
                            None,
                        )
                        if _env is not None:
                            _now = _dt.now(_tz.utc)
                            # Prefer the id the agent already minted (stable across
                            # envelope + persistence; avoids double id divergence).
                            _art_id = (
                                getattr(response, "artifact_id", None)
                                or _env.get("artifactId")
                                or f"{output_mode}-{_uuid.uuid4().hex[:8]}"
                            )
                            _definition = _env["definition"]  # config, NOT rows
                            _atype = _structured_type_map[output_mode]
                            _artifact = Artifact(
                                artifact_id=_art_id,
                                artifact_type=_atype,
                                title=f"{output_mode.title()} — {(getattr(response, 'input', None) or '')[:60]}",
                                created_at=_now,
                                updated_at=_now,
                                source_turn_id=client_message_id,
                                created_by=ArtifactCreator.AGENT,
                                definition=_definition,
                            )
                            asyncio.get_running_loop().create_task(
                                artifact_store.save_artifact(
                                    user_id=user_id,
                                    agent_id=agent_name or "",
                                    session_id=session_id,
                                    artifact=_artifact,
                                )
                            )

                    elif _is_legacy:
                        # Legacy path (chart / dataframe / export): persist response.data.
                        _now = _dt.now(_tz.utc)
                        _art_id = f"{output_mode}-{_uuid.uuid4().hex[:8]}"
                        _definition = (
                            response.data if isinstance(response.data, dict) else {"raw": str(response.data)[:10000]}
                        )
                        _artifact = Artifact(
                            artifact_id=_art_id,
                            artifact_type=_type_map.get(output_mode, ArtifactType.EXPORT),
                            title=f"{output_mode.title()} — {(getattr(response, 'input', None) or '')[:60]}",
                            created_at=_now,
                            updated_at=_now,
                            source_turn_id=client_message_id,
                            created_by=ArtifactCreator.AGENT,
                            definition=_definition,
                        )
                        asyncio.get_running_loop().create_task(
                            artifact_store.save_artifact(
                                user_id=user_id,
                                agent_id=agent_name or "",
                                session_id=session_id,
                                artifact=_artifact,
                            )
                        )
            except Exception as ex:
                self.logger.warning("Error scheduling artifact auto-save: %s", ex)

            return web.json_response(obj_response, dumps=json_encoder, content_type="application/json")

        elif output_format == "html":
            interactive = format_kwargs.get("interactive", False)
            if interactive:
                return self._serve_panel_dashboard(response)

            # Return HTML response
            html_content = response.response
            if isinstance(html_content, str):
                html_str = html_content
            elif hasattr(html_content, "_repr_html_"):
                # Panel/IPython displayable object (for HTML mode)
                html_str = html_content._repr_html_()
            elif hasattr(html_content, "__str__"):
                # Other objects with string representation
                html_str = str(html_content)
            else:
                html_str = str(html_content)

            return web.Response(text=html_str, content_type="text/html", charset="utf-8")

        else:  # markdown or text
            # Return plain text/markdown response
            content = response.content

            # Ensure it's a string
            if not isinstance(content, str):
                content = str(content)

            # Optionally append sources
            if format_kwargs.get("include_sources", False) and getattr(response, "source_documents", []):
                content += "\n\n## Sources\n"
                for idx, source in enumerate(response.source_documents, 1):
                    src_content = (
                        source.get("source", "") if isinstance(source, dict) else getattr(source, "source", "")
                    )
                    content += f"\n{idx}. {src_content[:200]}...\n"

            return web.Response(
                text=content, content_type="text/plain" if output_format == "text" else "text/markdown", charset="utf-8"
            )

        return output

    @staticmethod
    def _extract_infographic_explanation(response: "AIMessage") -> str:
        """Pull the LLM's narrative explanation for the infographic envelope.

        Prefers ``response.response`` (where ``PandasAgent`` stores the parsed
        ``explanation``), falling back to ``response.content``.  When the value
        is still a raw structured-output JSON string (e.g. Gemini emits
        ``{"explanation": "..."}``), the ``explanation`` field is unwrapped.

        Args:
            response: The agent's ``AIMessage``.

        Returns:
            The explanation text, or an empty string when none is available.
        """
        raw = getattr(response, "response", None) or getattr(response, "content", None)
        if raw is None:
            return ""
        if not isinstance(raw, str):
            return str(raw)
        stripped = raw.strip()
        if stripped.startswith("{") and '"explanation"' in stripped:
            try:
                parsed = json.loads(stripped)
            except (ValueError, TypeError):
                return raw
            if isinstance(parsed, dict) and parsed.get("explanation"):
                return str(parsed["explanation"])
        return raw

    def _format_infographic_response(
        self,
        response: "AIMessage",
        format_kwargs: Dict[str, Any],
        user_id: str = None,
        user_session: str = None,
        response_time_ms: int = None,
        agent_name: str = None,
        session_id: str = None,
        client_message_id: str = None,
    ) -> web.Response:
        """Return the INFOGRAPHIC JSON envelope or text/html for Accept: text/html.

        JSON envelope shape:
        ```json
        {
            "input": "...",
            "output": "<html_url or html_inline>",
            "output_mode": "infographic",
            "artifact_id": "...",
            "data": [ ... List[DatasetResult] ... ],
            "metadata": {
                "html_url": "...",
                "html_inline_omitted": false,
                "enhanced": false,
                "template_name": "...",
                "theme": "...",
                ...
            },
            "a2ui_envelope": {"version": "v1.0", "createSurface": {...}}   # FEAT-527: additive, omitted when None
        }
        ```
        ``Accept: text/html`` or ``?format=html`` returns the raw HTML body.
        """
        # Accept: text/html content-negotiation
        accept_header = self.request.headers.get("Accept", "")
        fmt_param = self.request.query.get("format", "")
        want_html = accept_header.startswith("text/html") or fmt_param == "html"

        if want_html:
            # Serve the artifact HTML directly.
            html_body = response.output if isinstance(response.output, str) else str(response.output or "")
            from parrot.handlers.csp import build_csp_headers, frame_ancestors_from_env
            from parrot.models.infographic import JSBundle

            meta = dict(getattr(response, "metadata", None) or {})
            raw_bundles = meta.get("js_bundles", [])
            bundles = [JSBundle.model_validate(b) if isinstance(b, dict) else b for b in raw_bundles]
            csp_headers = build_csp_headers(js_bundles=bundles, frame_ancestors=frame_ancestors_from_env())
            return web.Response(
                text=html_body,
                content_type="text/html",
                charset="utf-8",
                headers=csp_headers,
            )

        # Default: structured JSON envelope
        metadata = dict(getattr(response, "metadata", None) or {})
        artifact_id = getattr(response, "artifact_id", None)

        # Surface the LLM's narrative explanation.  The infographic post-loop
        # branch in PandasAgent returns early (bypassing the formatter), so the
        # explanation only survives on ``response.response``/``response.content``
        # — never in ``output`` (which carries the HTML URL or inline HTML).
        # Without this the frontend loses the textual summary entirely.
        explanation = self._extract_infographic_explanation(response)

        obj_response = {
            "input": response.input,
            "output": response.output,
            "response": explanation,
            "output_mode": "infographic",
            "artifact_id": artifact_id,
            "data": response.data,
            "metadata": {
                **metadata,
                "model": getattr(response, "model", None),
                "provider": getattr(response, "provider", None),
                "session_id": str(getattr(response, "session_id", "") or ""),
                "turn_id": str(getattr(response, "turn_id", "") or ""),
                "response_time": response_time_ms,
            },
            "sources": [],
            "tool_calls": [],
        }
        # FEAT-527: dual-emit — additive key only, byte-identical body when no
        # envelope was produced (G6).
        _a2ui_envelope = getattr(response, "a2ui_envelope", None)
        if _a2ui_envelope is not None:
            obj_response["a2ui_envelope"] = _a2ui_envelope
        _suggestions = _suggestions_payload(response)
        if _suggestions is not None:
            obj_response["suggestions"] = _suggestions
        return web.json_response(
            obj_response,
            dumps=json_encoder,
            content_type="application/json",
        )

    def _serve_panel_dashboard(self, response: AIMessage) -> web.Response:
        """
        Serve an interactive Panel dashboard.

        This converts the Panel object to a standalone HTML application
        with embedded JavaScript for interactivity.

        Args:
            response: AIMessage with Panel object in .content

        Returns:
            web.Response with interactive HTML
        """
        try:
            panel_obj = response.response
            # Create temporary file for the Panel HTML
            with tempfile.NamedTemporaryFile(mode="w", suffix=".html", delete=False) as tmp:
                tmp_path = tmp.name

            try:
                # Save Panel to HTML with all resources embedded
                panel_obj.save(
                    tmp_path,
                    embed=True,  # Embed all JS/CSS resources
                    title=f"AI Agent Response - {response.session_id[:8] if response.session_id else 'interactive'}",
                    resources="inline",  # Inline all resources
                )

                # Read the HTML content
                with open(tmp_path, "r", encoding="utf-8") as f:
                    html_content = f.read()

                # Return as HTML response
                return web.Response(text=html_content, content_type="text/html", charset="utf-8")

            finally:
                # Clean up temporary file
                if os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except Exception as e:
                        self.logger.warning("Failed to delete temp file %s: %s", tmp_path, e)

        except ImportError:
            self.logger.error("Panel library not available for interactive dashboards")
            # Fallback to static HTML
            return web.Response(text=str(response.content), content_type="text/html", charset="utf-8")
        except Exception as e:
            self.logger.error("Error serving Panel dashboard: %s", e, exc_info=True)
            # Fallback to error response
            return self.error(f"Error rendering interactive dashboard: {e}", status=500)

    async def debug_agent(self, agent):
        debug_info = {}

        # Safely get dataframes if available
        if hasattr(agent, "dataframes") and agent.dataframes:
            debug_info["dataframes"] = list(agent.dataframes.keys())
        else:
            debug_info["dataframes"] = []

        # Safely get df_metadata if available
        if hasattr(agent, "df_metadata") and agent.df_metadata:
            debug_info["df_metadata"] = {k: v["shape"] for k, v in agent.df_metadata.items()}
        else:
            debug_info["df_metadata"] = {}

        # Safely get pandas_tool if available
        if hasattr(agent, "_get_python_pandas_tool"):
            pandas_tool = agent._get_python_pandas_tool()
            debug_info["pandas_tool"] = {
                "exists": pandas_tool is not None,
                "dataframes": list(pandas_tool.dataframes.keys()) if pandas_tool else [],
            }
        else:
            debug_info["pandas_tool"] = {"exists": False, "dataframes": []}

        # Safely get metadata_tool if available
        if hasattr(agent, "_get_metadata_tool"):
            metadata_tool = agent._get_metadata_tool()
            debug_info["metadata_tool"] = {
                "exists": metadata_tool is not None,
                "dataframes": list(metadata_tool.dataframes.keys()) if metadata_tool else [],
                "metadata": list(metadata_tool.metadata.keys()) if metadata_tool else [],
            }
        else:
            debug_info["metadata_tool"] = {"exists": False, "dataframes": [], "metadata": []}

        return debug_info
