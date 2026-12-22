"""
Telegram Agent Wrapper.

Connects Telegram messages to AI-Parrot agents with per-chat conversation memory.
Supports:
- Direct messages (private chats)
- Group messages with @mentions
- Group commands (/ask)
- Channel posts (optional)
"""

from typing import Dict, Any, List, Optional, Tuple, TYPE_CHECKING, Callable, Awaitable, Sequence
from pathlib import Path
import asyncio
import contextlib
import tempfile
import re
import json
import secrets
import time
import markdown2
from aiogram import Bot, Router, F
from aiogram.enums import ChatAction, ChatType
from aiogram.types import (
    Message,
    ContentType,
    FSInputFile,
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeDefault,
    MenuButtonCommands,
    ReplyKeyboardRemove,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyParameters,
)
from aiogram.filters import CommandStart, Command
from parrot.integrations.core.state import IntegrationStateManager
from parrot.integrations.utils import parse_kwargs as _shared_parse_kwargs
from navconfig.logging import logging
from .callbacks import CallbackRegistry, CallbackContext, CallbackResult
from .suggestion_buttons import SUGGESTION_PREFIX, SuggestionButtonStore, build_suggestion_keyboard
from .context import telegram_chat_scope
from .models import TelegramAgentConfig
from .browser_login import (
    TELEGRAM_WRAPPERS_APP_KEY,
    PAGE_AUTH_METHODS,
    BrowserLoginEntry,
    BrowserVerificationError,
    BrowserVerifierUnavailableError,
    get_or_create_browser_login_registry,
    get_browser_identity_verifier,
    new_browser_state,
)
from .browser_verifiers import ensure_navigator_browser_verifiers
from .auth import (
    TelegramUserSession,
    AbstractAuthStrategy,
    BasicAuthStrategy,
    OAuth2AuthStrategy,
    AzureAuthStrategy,
    GoogleAuthStrategy,
    CompositeAuthStrategy,
)
from .filters import BotMentionedFilter
from .operator_commands import OperatorCommandsMixin
from parrot.integrations.core.auth.post_auth import PostAuthRegistry
from parrot.integrations.telegram.post_auth_connection import PendingLoginAttempt, PendingLoginCoordinator
from .utils import extract_query_from_mention
from ..parser import parse_response, ParsedResponse
from ..media_download import MediaDownloadRefused, allowed_media_hosts, temp_download
from ...auth.context import UserContext
from ...models.outputs import OutputMode
from parrot.skills.tenancy import set_active_skill
from parrot.tools.context_bound import local_attributes, tool_manager_targets

if TYPE_CHECKING:
    from aiohttp import web
    from parrot.auth.credentials import AuthRequiredPayload
    from parrot.auth.principal import Principal
    from ...bots.abstract import AbstractBot
    from ...memory import ConversationMemory
    from ...voice.transcriber import VoiceTranscriber
    from ...voice.tts.synthesizer import VoiceSynthesizer  # FEAT-213


logger = logging.getLogger("parrot.Telegram.Wrapper")


async def principal_for_session(
    session: TelegramUserSession,
    *,
    tenant_id: Optional[str] = None,
) -> Optional["Principal"]:
    """Return the Navigator principal for a finalized or persisted Telegram session."""
    from parrot.auth.principal import Principal, resolve_principal

    if session.authenticated and session.nav_user_id:
        return Principal(
            user_id=str(session.nav_user_id),
            tenant_id=tenant_id,
            channel="telegram",
            channel_user_id=str(session.telegram_id),
        )
    try:
        return await resolve_principal("telegram", str(session.telegram_id))
    except Exception:  # noqa: BLE001 - identity resolution must fail closed
        logger.warning(
            "Could not resolve persisted principal for telegram user %s",
            session.telegram_id,
            exc_info=True,
        )
        return None


class TelegramAgentWrapper(OperatorCommandsMixin):
    """
    Wraps an Agent/AgentCrew/AgentFlow for Telegram integration.

    Manages:
    - Per-chat conversation memory
    - Message routing from Telegram to agent
    - Response formatting for Telegram
    - File/image handling

    Attributes:
        agent: The AI-Parrot agent instance
        bot: The aiogram Bot instance
        config: Telegram configuration for this agent
        router: aiogram Router with registered handlers
        conversations: Per-chat conversation memories
    """

    @staticmethod
    def _tts_audio_to_ogg(audio: bytes, mime_format: str) -> bytes:
        """Decode TTS audio by MIME type and export it as OGG/Opus.

        Args:
            audio: Source audio bytes.
            mime_format: MIME type describing ``audio``. Unknown types retain
                the legacy Gemini raw PCM interpretation.

        Returns:
            OGG/Opus encoded audio bytes suitable for Telegram voice notes.
        """
        import io

        from pydub import AudioSegment

        source_formats = {
            "audio/wav": "wav",
            "audio/mpeg": "mp3",
            "audio/ogg": "ogg",
        }
        if mime_format in source_formats:
            segment = AudioSegment.from_file(io.BytesIO(audio), format=source_formats[mime_format])
        else:
            segment = AudioSegment(
                data=audio,
                sample_width=2,
                frame_rate=24000,
                channels=1,
            )

        buffer = io.BytesIO()
        segment.export(buffer, format="ogg", codec="libopus")
        return buffer.getvalue()

    def __init__(
        self,
        agent: "AbstractBot",
        bot: Bot,
        config: TelegramAgentConfig,
        agent_commands: list = None,
        *,
        app: Optional["web.Application"] = None,
    ):
        self.agent = agent
        self.bot = bot
        self.config = config
        # aiohttp application carrying shared services
        # (``jira_oauth_manager``, ``authdb``/``database``, ``redis``).
        # Optional so non-aiohttp callers keep working; FEAT-108 combined
        # flow and /connect_jira require it to be set.
        self.app = app
        self.router = Router()
        self.conversations: Dict[int, "ConversationMemory"] = {}
        self.logger = logging.getLogger(f"TelegramWrapper.{config.name}")

        # Cache the bot's non-secret numeric id (token prefix before ``:``) and
        # register the full token with the reminder module so a scheduled
        # ``deliver_reminder`` can deliver through THIS bot instead of the
        # global TELEGRAM_BOT_TOKEN env default. Only the numeric id is ever
        # persisted in the APScheduler job; the token stays in process memory.
        self._bot_id: Optional[str] = self._resolve_bot_id(bot, config)
        _bot_token = getattr(config, "bot_token", None)
        if self._bot_id and isinstance(_bot_token, str):
            try:
                from parrot.tools.reminder import register_telegram_bot

                register_telegram_bot(self._bot_id, _bot_token)
            except Exception:  # noqa: BLE001 - reminders are optional
                self.logger.debug(
                    "Could not register Telegram bot token for reminders",
                    exc_info=True,
                )

        # Agent-declared commands (from @telegram_command decorator).
        # TelegramBotManager passes these explicitly, but IntegrationManager
        # constructs wrappers directly, so discover here as a fallback.
        if agent_commands is None:
            from .decorators import discover_telegram_commands

            self._agent_commands: list = discover_telegram_commands(agent)
        else:
            self._agent_commands = agent_commands
        # Integration commands registered by this wrapper (Jira, MCP, etc.).
        # ``get_bot_commands`` consumes this list for both /commands and the
        # Telegram Desktop command menu.
        self._platform_commands: list[tuple[str, str]] = []
        # Per-user session cache (keyed by Telegram user ID)
        self._user_sessions: Dict[int, TelegramUserSession] = {}

        # Serializes ``self.agent.tool_manager`` swap in singleton_agent mode.
        # Concurrent Telegram messages would otherwise race on the shared
        # agent's tool_manager attribute (user A's swap visible to user B).
        # Only acquired when ``config.singleton_agent`` is True; the
        # per-user-agent mode does not need it because each user has its
        # own agent instance.
        self._agent_lock: asyncio.Lock = asyncio.Lock()

        # FEAT-120: Per-chat message ID → text snippet cache for O(1) reply lookup.
        # Structure: {chat_id: {message_id: text_snippet[:200]}}
        # Each chat is capped at 100 entries (FIFO eviction).
        self._message_id_cache: Dict[int, Dict[int, str]] = {}

        # ─── FEAT-108 / FEAT-109: Secondary auth providers ───
        # Built BEFORE the auth strategy so AzureAuthStrategy can receive
        # the registry at construction time (Approach A, TASK-778).
        # Populated from config.post_auth_actions; empty if not configured.
        # Missing services degrade gracefully (combined flow is disabled).
        self._post_auth_registry: PostAuthRegistry = PostAuthRegistry()
        self._identity_service()
        self._init_post_auth_providers()
        self._login_coordinator = PendingLoginCoordinator(
            finalize=self._finalize_login_attempt,
            on_failed=self._fail_login_attempt,
            on_expired=self._expire_login_attempt,
        )
        self._attach_login_coordinator()

        # Auth strategy (Composite, Azure, OAuth2, or Basic, depending on config)
        # FEAT-109: extracted to _build_auth_strategy; routes to CompositeAuthStrategy
        # when auth_methods lists >= 2 entries.
        self._auth_strategy = self._build_auth_strategy(config)

        # ─── NEW: Callback infrastructure ───
        self._callback_registry = CallbackRegistry()
        self._state_manager = IntegrationStateManager()

        # FEAT-752: follow-up chips as inline buttons (opt-in). Registered before _register_handlers() so the
        # callback_query route is installed even when the agent has no @telegram_callback methods.
        self._suggestion_buttons: Optional[SuggestionButtonStore] = None
        if getattr(config, "suggestion_buttons", False):
            self._suggestion_buttons = SuggestionButtonStore(ttl_s=config.suggestion_button_ttl_s)
            self._callback_registry.register(
                SUGGESTION_PREFIX, self._on_suggestion_press, "Replay a follow-up suggestion chip"
            )

        # We need the orchestrator if this is a managed environment
        discovered = self._callback_registry.discover_from_agent(self.agent)
        if discovered:
            self.logger.info(
                f"Discovered {discovered} callback handler(s): " f"{', '.join(self._callback_registry.prefixes)}"
            )
        # Give the agent a back-reference to the wrapper (for proactive messaging)
        if hasattr(self.agent, "set_wrapper"):
            self.agent.set_wrapper(self)

        # Voice transcriber (lazy — created on first voice message)
        self._transcriber: Optional["VoiceTranscriber"] = None

        # Voice synthesizer for TTS reply (lazy — created on first voice reply)
        # FEAT-213: opt-in via config.tts_enabled
        self._synthesizer: Optional["VoiceSynthesizer"] = None
        # Prevents a race when two concurrent voice messages both find
        # _synthesizer is None and attempt lazy creation simultaneously.
        self._synthesizer_lock: asyncio.Lock = asyncio.Lock()

        # Register message handlers
        self._register_handlers()
        # FEAT-854: browser-mode login wiring (no-op in webview mode).
        self._setup_browser_mode()

    def _register_handlers(self) -> None:
        """Register aiogram message handlers on the router."""
        # /start command (works in both private and group chats)
        self.router.message.register(self.handle_start, CommandStart())

        # /help command — briefing with available options
        self.router.message.register(self.handle_help, Command("help"))

        # /whoami — agent name and description
        self.router.message.register(self.handle_whoami, Command("whoami"))

        # /commands — list all registered commands
        self.router.message.register(self.handle_commands, Command("commands"))

        # /clear command to reset conversation
        self.router.message.register(self.handle_clear, Command("clear"))

        # /tool <name> [args] — invoke a tool by name
        self.router.message.register(self.handle_tool, Command("tool"))

        # /skill <name> [args] — invoke a skill (file-based or DB-backed)
        # declared via SkillRegistryMixin
        self.router.message.register(self.handle_skill, Command("skill"))

        # /function <method> [key=val ...] — invoke agent method with kwargs
        self.router.message.register(self.handle_function, Command("function"))

        # /question <text> — pure LLM query without tools
        self.router.message.register(self.handle_question, Command("question"))

        # /call command to invoke agent methods (backward compat)
        self.router.message.register(self.handle_call, Command("call"))

        # /login — authenticate via configured strategy (if enabled)
        if self.config.enable_login and self._auth_strategy:
            self.router.message.register(self.handle_login, Command("login"))
            self.router.message.register(self.handle_logout, Command("logout"))
            # Handle WebApp data returned from login page
            self.router.message.register(
                self.handle_web_app_data,
                F.web_app_data,
            )

        # Register generic connection commands and their provider aliases.
        self._register_connection_commands()

        # Register /add_mcp, /list_mcp, /remove_mcp so users can attach
        # their own HTTP MCP server (e.g. Fireflies.ai) to their session.
        self._register_mcp_commands()

        # Register custom commands from config YAML
        for cmd_name, method_name in self.config.commands.items():
            self._register_custom_command(cmd_name, method_name)

        # Register agent-declared commands (@telegram_command decorator)
        self._register_agent_commands()

        from parrot.integrations.core.queued import discover_queued_commands
        from .queued_commands import TelegramQueuedCommands

        commands = discover_queued_commands(self.agent)
        self._queued_commands = TelegramQueuedCommands(self, commands) if commands else None
        if self._queued_commands:
            self._add_platform_commands(self._queued_commands.register(self.router))

        # ─── Knowledge upload (FEAT-647) — before generic text/document handlers ───
        self._knowledge_upload = None
        if self.config.knowledge_upload.enabled:
            from .knowledge_upload import TelegramKnowledgeUpload

            self._knowledge_upload = TelegramKnowledgeUpload(self)
            self._add_platform_commands(self._knowledge_upload.register(self.router))

        # ─── Operator Commands (FEAT-210) — before generic text handler ───
        # Must be registered here, before the generic message handler so that
        # Command("x") filters catch these commands before the text handler does.
        if getattr(self.config, "enable_operator_commands", True):
            self._register_operator_commands()

        # ─── Group/Channel Handlers (must be before generic text handler) ───

        # /ask command in groups (e.g., "/ask what is Python?" or "/ask@botname query")
        if self.config.enable_group_commands:
            self.router.message.register(
                self.handle_group_ask,
                Command("ask"),
                F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
            )

        # @mention in group messages
        if self.config.enable_group_mentions:
            self.router.message.register(
                self.handle_group_mention,
                BotMentionedFilter(),
                F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
            )

        # Channel post handlers (if enabled)
        if self.config.enable_channel_posts:
            self.router.channel_post.register(self.handle_channel_mention, BotMentionedFilter())

        # ─── Private Chat Handlers ───

        # Private chat text messages
        self.router.message.register(
            self.handle_message,
            F.chat.type == ChatType.PRIVATE,
            F.content_type == ContentType.TEXT,
        )

        # Photo messages (private only for now)
        self.router.message.register(
            self.handle_photo,
            F.chat.type == ChatType.PRIVATE,
            F.content_type == ContentType.PHOTO,
        )

        # Document messages (private only for now)
        self.router.message.register(
            self.handle_document,
            F.chat.type == ChatType.PRIVATE,
            F.content_type == ContentType.DOCUMENT,
        )

        # Voice notes (private only — microphone recordings)
        self.router.message.register(
            self.handle_voice,
            F.chat.type == ChatType.PRIVATE,
            F.content_type == ContentType.VOICE,
        )

        # Audio files (private only — forwarded audio)
        self.router.message.register(
            self.handle_voice,
            F.chat.type == ChatType.PRIVATE,
            F.content_type == ContentType.AUDIO,
        )

        # ─── NEW: Callback Query Handler ───
        if self._callback_registry:
            self.router.callback_query.register(self._handle_callback_query)
            self.logger.info(f"Registered callback_query handler for prefixes: " f"{self._callback_registry.prefixes}")

    def _register_custom_command(self, cmd_name: str, method_name: str) -> None:
        """Register a custom command that calls an agent method."""

        async def custom_handler(message: Message) -> None:
            await self._execute_agent_method(message, method_name, message.text or "")

        self.router.message.register(custom_handler, Command(cmd_name))
        self.logger.info("Registered custom command /%s -> %s()", cmd_name, method_name)

    def _add_platform_commands(self, entries: list[tuple[str, str]]) -> None:
        """Record wrapper-registered commands for menus and /commands."""
        existing = {self._sanitize_command_name(command) for command, _description in self._platform_commands}
        for command, description in entries:
            normalized = self._sanitize_command_name(command)
            if normalized is None:
                self.logger.warning("Skipping platform command with invalid name %r", command)
                continue
            if normalized in existing:
                continue
            self._platform_commands.append((command, description))
            existing.add(normalized)

    def _integrations_service(self) -> Any:
        """Build the shared connection service configuration for Telegram flows."""
        from parrot.auth.oauth2.service import IntegrationsService

        app = self.app if self.app is not None else {}
        vault = None
        db_pool = app.get("authdb") or app.get("database")
        if db_pool is not None:
            try:
                from parrot.services.vault_token_sync import VaultTokenSync

                vault = VaultTokenSync(db_pool=db_pool, redis=app.get("redis"))
            except ImportError:
                self.logger.warning("Connection token vault is unavailable on this bot.")
        return IntegrationsService(vault, authorizer=app.get("connection_authorizer"))

    def _register_connection_commands(self) -> None:
        """Register generic connection commands plus Jira and Office365 aliases."""
        from parrot.integrations.core.auth.connections import ConnectionCommandService

        from .connection_commands import register_connection_commands
        from .jira_commands import register_jira_commands
        from .office365_commands import register_office365_commands

        app = self.app if self.app is not None else {}
        commands = ConnectionCommandService(
            service=self._integrations_service(),
            app=app,
            channel="telegram",
            allowlist=self.config.connection_providers,
        )
        self._connection_commands = commands
        has_connectable_provider = bool(commands.connectable_providers())
        methods = set(getattr(self.config, "auth_methods", []) or [])
        if not has_connectable_provider and "oauth2" not in methods:
            return

        def _session_provider(telegram_id: int) -> TelegramUserSession:
            session = self._user_sessions.get(telegram_id)
            if session is None:
                session = TelegramUserSession(telegram_id=telegram_id)
                self._user_sessions[telegram_id] = session
            return session

        async def _principal_source(update: Any) -> Optional["Principal"]:
            # ``from_user`` is the acting user on both Message and CallbackQuery; a callback's own
            # ``.message`` was sent by the bot, so it must never be used to pick the session.
            session = self._get_user_session(update)
            await self._ensure_principal_link(session)
            return await principal_for_session(session, tenant_id=self.config.tenant)

        def _context_source(update: Any, principal: "Principal") -> Any:
            return self._connection_permission_context(self._get_user_session(update), principal)

        def _extra_state_factory(update: Any) -> Dict[str, Any]:
            message = update.message if isinstance(update, CallbackQuery) else update
            self._record_connect_bot(self._get_user_session(update))
            return {"chat_id": message.chat.id, "bot_id": self._bot_id}

        def _clear_jira_session(telegram_id: int, provider_id: str) -> None:
            if provider_id != "jira":
                return
            session = self._user_sessions.get(telegram_id)
            if session is not None:
                session.clear_jira_auth()

        if has_connectable_provider:
            self._add_platform_commands(
                register_connection_commands(
                    self.router,
                    commands=commands,
                    principal_source=_principal_source,
                    context_source=_context_source,
                    extra_state_factory=_extra_state_factory,
                    on_disconnected=_clear_jira_session,
                )
            )
            if commands.resolve_provider("jira") is not None:
                register_jira_commands(
                    self.router,
                    commands=commands,
                    principal_source=_principal_source,
                    context_source=_context_source,
                    extra_state_factory=_extra_state_factory,
                    on_disconnected=_clear_jira_session,
                )
                self._add_platform_commands(
                    [
                        ("connect_jira", "Connect Jira account"),
                        ("disconnect_jira", "Disconnect Jira account"),
                        ("jira_status", "Show Jira connection status"),
                    ]
                )

        if has_connectable_provider or "oauth2" in methods:
            register_office365_commands(
                self.router,
                _session_provider,
                commands=commands,
                principal_source=_principal_source,
                context_source=_context_source,
                extra_state_factory=_extra_state_factory,
            )
            self._add_platform_commands(
                [
                    ("connect_office365", "Connect Office365 delegated access"),
                    ("disconnect_office365", "Disconnect Office365 access"),
                    ("office365_status", "Show Office365 connection status"),
                ]
            )
        self._register_jira_session_hook()

    def _record_connect_bot(self, session: Optional[TelegramUserSession]) -> None:
        """Tell the notifier which bot this principal uses, so later events without a chat still find it."""
        notifier = self.app.get("telegram_connection_notifier") if self.app is not None else None
        if (
            notifier is None
            or session is None
            or not session.authenticated
            or not session.nav_user_id
            or not self._bot_id
        ):
            return
        notifier.record_connect_bot(str(session.nav_user_id), str(self._bot_id))

    def _attach_login_coordinator(self) -> None:
        """Route this bot's staged-login completions to its coordinator once the app notifier exists.

        The integrations manager creates the notifier after the wrapper, so it calls this again then; the call is
        idempotent and a no-op while there is no notifier.
        """
        notifier = self.app.get("telegram_connection_notifier") if self.app is not None else None
        coordinator = getattr(self, "_login_coordinator", None)
        if notifier is not None and coordinator is not None:
            notifier.set_login_coordinator(coordinator, bot_id=self._bot_id)

    def _register_jira_session_hook(self) -> None:
        """Keep the ``<jira>`` prompt block in sync through the generic notifier (FEAT-776 M7)."""
        notifier = self.app.get("telegram_connection_notifier") if self.app is not None else None
        if notifier is None:
            return

        def on_completed(telegram_id: int, event: Any) -> None:
            session = self._user_sessions.get(telegram_id)
            if session is None:
                return
            session.set_jira_authenticated(
                account_id=event.account_id,
                email=None,
                display_name=event.display_name,
                cloud_id=None,
            )

        def on_revoked(telegram_id: int, event: Any) -> None:
            del event
            session = self._user_sessions.get(telegram_id)
            if session is not None:
                session.clear_jira_auth()

        notifier.register_session_hook("jira", bot_id=self._bot_id, on_completed=on_completed, on_revoked=on_revoked)

    def _register_mcp_commands(self) -> None:
        """Wire ``/add_mcp``, ``/list_mcp`` and ``/remove_mcp``.

        Per-user MCP servers live on the user's isolated ``ToolManager``
        clone built by ``_initialize_user_context``. The handler module
        only needs a resolver to fetch that per-user ToolManager on demand.
        Persistence across restarts (DocumentDB + Vault) is opt-in via
        ``USE_DOCUMENTDB``; when disabled the commands degrade gracefully —
        servers still work for the current session but are not saved.
        """
        from .mcp_commands import register_mcp_commands

        async def _resolver(message: Message) -> Optional[Any]:
            session = self._get_user_session(message)
            # Build per-user state on demand so users can issue /add_mcp
            # immediately after /login even if they haven't spoken to the
            # agent yet.
            if not session.post_login_ran:
                await self._initialize_user_context(session, message=message)
            return self._get_user_tool_manager(session)

        register_mcp_commands(self.router, _resolver)
        self._add_platform_commands(
            [
                ("add_mcp", "Add an MCP server"),
                ("list_mcp", "List MCP servers"),
                ("remove_mcp", "Remove an MCP server"),
            ]
        )
        self.logger.info(
            "Registered MCP commands: /add_mcp, /list_mcp, /remove_mcp " "(vault-backed credentials)",
        )

    def _get_user_tool_manager(self, session: TelegramUserSession) -> Optional[Any]:
        """Return the ToolManager the user should mutate for MCP commands.

        In ``singleton_agent`` mode this is ``session.tool_manager`` (the
        clone). In full-clone mode it is the per-user agent's own
        ToolManager. ``None`` when neither is populated yet (init skipped
        or failed).
        """
        if self.config.singleton_agent:
            return session.tool_manager
        if session.user_agent is not None:
            return getattr(session.user_agent, "tool_manager", None)
        return None

    # ──────────────────────────────────────────────────────────────────
    # FEAT-108 — Post-authentication providers (combined flow)
    # ──────────────────────────────────────────────────────────────────

    def _init_post_auth_providers(self) -> None:
        """Register configured post-auth actions backed by OAuth2 providers."""
        actions = getattr(self.config, "post_auth_actions", None) or []
        if not actions:
            return

        if self.app is None:
            self.logger.warning(
                "post_auth_actions configured but aiohttp app not provided "
                "to TelegramAgentWrapper; combined flow disabled."
            )
            return

        from parrot.auth.oauth2.registry import OAuth2ProviderRegistry
        from parrot.integrations.telegram.post_auth_connection import ConnectionPostAuthProvider
        from parrot.integrations.telegram.post_auth_jira import JiraPostAuthProvider

        provider_registry = OAuth2ProviderRegistry()
        service = self._integrations_service()

        for action in actions:
            registered = provider_registry.get(action.provider)
            if registered is None or getattr(registered, "manager", None) is None:
                self.logger.warning(
                    "post_auth_actions provider '%s' is not a registered provider at startup; skipping.",
                    action.provider,
                )
                continue
            if action.provider == "jira":
                provider = JiraPostAuthProvider(
                    service=service,
                    app=self.app,
                )
            else:
                provider = ConnectionPostAuthProvider(
                    action.provider,
                    service=service,
                    app=self.app,
                )
            self._post_auth_registry.register(provider)
            self.logger.info(
                "Registered PostAuthProvider '%s' (required=%s)",
                action.provider,
                action.required,
            )

    def _identity_service(self) -> Optional[Any]:
        """Return the cached identity service, or ``None`` when unavailable."""
        if hasattr(self, "_identity_service_cache"):
            return self._identity_service_cache

        self._identity_service_cache = None
        db_pool = None
        if self.app is not None:
            db_pool = self.app.get("authdb") or self.app.get("database")
        if db_pool is None:
            self.logger.warning(
                "Telegram principal links are unavailable: app['authdb']/app['database'] is not configured."
            )
            return None

        try:
            from parrot.services.identity_mapping import IdentityMappingService
        except ImportError:
            self.logger.warning("Telegram principal links are unavailable: identity mapping service is not installed.")
            return None

        self._identity_service_cache = IdentityMappingService(db_pool)
        return self._identity_service_cache

    async def _persist_principal_link(self, session: TelegramUserSession) -> bool:
        """Write the exclusive Telegram identity row without failing login."""
        if not session.authenticated or not session.nav_user_id:
            return False
        service = self._identity_service()
        if service is None:
            return False
        try:
            await service.link_channel_identity(
                nav_user_id=str(session.nav_user_id),
                auth_provider="telegram",
                provider_user_id=str(session.telegram_id),
                auth_data={
                    "telegram_id": session.telegram_id,
                    "username": session.telegram_username,
                },
                display_name=session.display_name,
                email=session.nav_email,
            )
        except Exception:  # noqa: BLE001 - a link failure must not fail login
            self.logger.warning(
                "Could not persist telegram principal link for tg:%s",
                session.telegram_id,
                exc_info=True,
            )
            return False
        session.principal_link_persisted = True
        self._record_connect_bot(session)
        return True

    async def _ensure_principal_link(self, session: TelegramUserSession) -> bool:
        """Backfill a finalized session's principal link once per session."""
        if session.principal_link_persisted or not session.authenticated or not session.nav_user_id:
            return session.principal_link_persisted
        return await self._persist_principal_link(session)

    def _connection_permission_context(
        self,
        session: TelegramUserSession,
        principal: "Principal",
    ) -> Any:
        """Build a fresh trusted permission context for connection service calls."""
        from parrot.auth.permission import PermissionContext, UserSession

        user_session = UserSession(
            user_id=principal.user_id,
            tenant_id=self.config.tenant or "default",
            roles=frozenset(),
        )
        return PermissionContext(
            session=user_session,
            channel="telegram",
            channel_user_id=str(session.telegram_id),
            extra={"telegram_id": session.telegram_id},
        )

    def _is_combined_payload(self, data: Dict[str, Any]) -> bool:
        """Return True if ``data`` contains any configured secondary auth key."""
        actions = getattr(self.config, "post_auth_actions", None) or []
        return any(action.provider in data and isinstance(data.get(action.provider), dict) for action in actions)

    async def _build_next_auth_url(
        self,
        session: TelegramUserSession,
    ) -> Tuple[Optional[str], bool]:
        """Build the redirect URL for the first configured post-auth provider.

        Returns:
            ``(next_auth_url, required)``. Returns ``(None, False)`` if the
            provider has no registered instance or URL construction fails.
        """
        actions = getattr(self.config, "post_auth_actions", None) or []
        for action in actions:
            provider = self._post_auth_registry.get(action.provider)
            if provider is None:
                continue
            try:
                callback_base = getattr(self.config, "public_base_url", "")
                url = await provider.build_auth_url(
                    session=session,
                    config=self.config,
                    callback_base_url=callback_base,
                )
                return url, action.required
            except Exception:  # noqa: BLE001
                self.logger.exception(
                    "Failed to build next_auth_url for provider '%s'",
                    action.provider,
                )
                return None, action.required
        return None, False

    # ------------------------------------------------------------------
    # FEAT-109: Auth strategy selection (extracted from __init__)
    # ------------------------------------------------------------------

    def _build_auth_strategy(self, config: "TelegramAgentConfig") -> Optional[AbstractAuthStrategy]:
        """Build and return the appropriate auth strategy for this agent.

        Routes based on the normalized ``config.auth_methods`` list:
        - 0 methods → ``None`` (authentication disabled).
        - 1 method  → the corresponding single-method strategy.
        - 2+ methods → ``CompositeAuthStrategy`` wrapping all valid members.

        Member strategies that are missing required config (e.g. ``azure``
        without ``azure_auth_url``) are skipped with a logged warning rather
        than raising.

        Args:
            config: TelegramAgentConfig with ``auth_methods`` already
                normalized by ``__post_init__`` (TASK-780).

        Returns:
            An ``AbstractAuthStrategy`` instance, or ``None`` if no methods
            are configured or all listed methods lack required config.
        """
        methods = list(getattr(config, "auth_methods", None) or [])
        if not methods:
            return None

        # enable_login=False means authentication is deliberately off for
        # this bot. auth_methods always has at least the "basic" default
        # (auth_method defaults to "basic" and __post_init__ normalizes it
        # into the list), so without this gate a bot with login disabled
        # and no auth_url would hit the "required config missing" warning
        # for a strategy it never intended to use.
        if not getattr(config, "enable_login", True):
            self.logger.debug(
                "Agent '%s': enable_login is False; skipping auth strategy.",
                getattr(config, "name", "?"),
            )
            return None

        if len(methods) == 1:
            return self._build_single_strategy(methods[0], config)

        # Multi-method: build each member and wrap in Composite.
        strategies = {}
        for m in methods:
            strat = self._build_single_strategy(m, config)
            if strat is not None:
                strategies[m] = strat

        if not strategies:
            self.logger.warning(
                "Agent '%s': auth_methods listed but no valid strategy built; " "authentication disabled.",
                getattr(config, "name", "?"),
            )
            return None

        if len(strategies) == 1:
            # Only one survived config validation — no need for Composite.
            return next(iter(strategies.values()))

        return CompositeAuthStrategy(
            strategies=strategies,
            login_page_url=getattr(config, "login_page_url", None) or "",
        )

    def _build_single_strategy(self, method: str, config: "TelegramAgentConfig") -> Optional[AbstractAuthStrategy]:
        """Build a single-method auth strategy instance.

        Args:
            method: One of ``"basic"``, ``"azure"``, ``"oauth2"``.
            config: TelegramAgentConfig.

        Returns:
            The strategy instance, or ``None`` if required config is absent.
        """
        if method == "basic" and config.auth_url:
            # BasicAuthStrategy does NOT receive the post_auth_registry here.
            # It participates in the combined-auth flow via the wrapper's
            # _handle_combined_auth path, not via constructor injection.
            # AzureAuthStrategy uses Approach A (registry injected at
            # construction) because it drives the chain itself after JWT decode.
            return BasicAuthStrategy(config.auth_url, config.login_page_url)

        if method == "azure" and config.azure_auth_url:
            return AzureAuthStrategy(
                auth_url=config.auth_url or config.azure_auth_url,
                azure_auth_url=config.azure_auth_url,
                login_page_url=config.login_page_url,
                # Approach A (TASK-778): inject registry so Azure runs the chain
                # after successful JWT decode without wrapper involvement.
                post_auth_registry=self._post_auth_registry,
            )

        if method == "google" and config.google_auth_url:
            return GoogleAuthStrategy(
                auth_url=config.auth_url or config.google_auth_url,
                google_auth_url=config.google_auth_url,
                login_page_url=config.login_page_url,
                post_auth_registry=self._post_auth_registry,
            )

        if method == "oauth2" and config.oauth2_client_id:
            return OAuth2AuthStrategy(config)

        self.logger.warning(
            "Agent '%s': auth_method '%s' listed but required config missing; " "skipping.",
            getattr(config, "name", "?"),
            method,
        )
        return None

    def _register_agent_commands(self) -> None:
        """Register commands declared via @telegram_command on the agent."""
        for cmd_info in self._agent_commands:
            cmd_name = cmd_info["command"]
            method = cmd_info["method"]
            parse_mode = cmd_info.get("parse_mode", "raw")

            async def agent_cmd_handler(
                message: Message,
                _method=method,
                _parse_mode=parse_mode,
                _cmd_name=cmd_name,
            ) -> None:
                chat_id = message.chat.id
                if not self._is_authorized(chat_id):
                    await message.answer("⛔ You are not authorized to use this bot.")
                    return
                text = (message.text or "").split(maxsplit=1)
                raw_args = text[1] if len(text) > 1 else ""
                typing_task = asyncio.create_task(self._typing_indicator(chat_id))
                try:
                    with telegram_chat_scope(chat_id):
                        if _parse_mode == "keyword":
                            kwargs = self._parse_kwargs(raw_args)
                            result = (
                                await _method(**kwargs) if asyncio.iscoroutinefunction(_method) else _method(**kwargs)
                            )
                        elif _parse_mode == "positional":
                            args = raw_args.split() if raw_args else []
                            result = await _method(*args) if asyncio.iscoroutinefunction(_method) else _method(*args)
                        else:  # raw
                            result = (
                                await _method(raw_args) if asyncio.iscoroutinefunction(_method) else _method(raw_args)
                            )
                        typing_task.cancel()
                        parsed = self._parse_response(result)
                        await self._send_parsed_response(message, parsed)
                except Exception as e:
                    typing_task.cancel()
                    self.logger.error(f"Error in agent command /{_cmd_name}: {e}", exc_info=True)
                    await message.answer(f"❌ Error: {str(e)[:200]}")
                finally:
                    typing_task.cancel()

            self.router.message.register(agent_cmd_handler, Command(cmd_name))
            self.logger.info(f"Registered agent command /{cmd_name} -> {cmd_info['method_name']}()")

    # Telegram Bot API constraints for BotCommand entries.
    # A single invalid entry makes the whole `setMyCommands` call 400, which
    # silently wipes the menu for every user, so we normalize aggressively.
    _CMD_NAME_RE = re.compile(r"^[a-z0-9_]{1,32}$")
    _CMD_DESC_MAX = 256

    @classmethod
    def _sanitize_command_name(cls, raw: Any) -> Optional[str]:
        """Normalize a command name to Telegram's ``^[a-z0-9_]{1,32}$``.

        Lowercases, replaces hyphens and whitespace with underscores, drops
        anything else, and truncates to 32 chars. Returns ``None`` when the
        result is empty (caller should drop that command).
        """
        if not isinstance(raw, str):
            return None
        s = raw.strip().lower().lstrip("/")
        s = re.sub(r"[\s-]+", "_", s)
        s = re.sub(r"[^a-z0-9_]", "", s)
        s = s[:32]
        return s if s else None

    @classmethod
    def _sanitize_command_description(cls, raw: Any, fallback: str) -> str:
        """Collapse whitespace and enforce Telegram's 1..256 char window.

        Telegram rejects descriptions containing newlines or exceeding 256
        characters. Docstrings (the default for ``@telegram_command``) almost
        always contain newlines and leading indentation, which is why this
        silently killed the entire menu for agents that used the decorator.
        """
        text = "" if raw is None else str(raw)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            text = fallback
        return text[: cls._CMD_DESC_MAX]

    def _make_bot_command(self, command: Any, description: Any, *, fallback_desc: str) -> Optional[BotCommand]:
        """Build a validated ``BotCommand`` or return ``None`` with a warning.

        Returning ``None`` for a single bad entry lets the caller skip it
        rather than losing the whole menu to a 400 from Telegram.
        """
        name = self._sanitize_command_name(command)
        if name is None:
            self.logger.warning("Dropping Telegram command with invalid name %r", command)
            return None
        if not self._CMD_NAME_RE.match(name):
            self.logger.warning(
                "Dropping Telegram command %r: name %r violates Telegram rules",
                command,
                name,
            )
            return None
        desc = self._sanitize_command_description(description, fallback_desc)
        return BotCommand(command=name, description=desc)

    def get_bot_commands(self) -> list:
        """Build list of ``BotCommand`` for Telegram ``setMyCommands`` API.

        Every entry is sanitized and duplicates are dropped so a single bad
        definition (e.g. a docstring-derived description with newlines, or a
        YAML command name with uppercase letters) cannot wipe out the entire
        menu for this bot.
        """
        raw_entries: list[tuple[str, str]] = [
            ("start", "Start conversation"),
            ("help", "Show help and available options"),
            ("whoami", "Agent name and description"),
            ("commands", "List all available commands"),
            ("clear", "Reset conversation memory"),
            ("tool", "Call a tool by name"),
            ("skill", "Invoke a skill by name"),
            ("function", "Call an agent method"),
            ("question", "Ask the LLM directly (no tools)"),
            ("call", "Call an agent method (legacy)"),
        ]
        # Authentication commands (when enabled)
        auth_strategy = getattr(self, "_auth_strategy", None) or getattr(self, "_auth_client", None)
        if self.config.enable_login and auth_strategy:
            methods = getattr(self.config, "auth_methods", [])
            if len(methods) > 1:
                login_desc = "Sign in"
            elif "oauth2" in methods:
                provider = getattr(self.config, "oauth2_provider", "oauth2") or "oauth2"
                login_desc = f"Sign in with {provider.capitalize()}"
            elif "azure" in methods:
                login_desc = "Sign in with Azure"
            else:
                login_desc = "Sign in with Navigator"
            raw_entries.append(("login", login_desc))
            raw_entries.append(("logout", "Sign out"))
        # Wrapper-registered integration commands.
        for cmd_name, description in getattr(self, "_platform_commands", []):
            raw_entries.append((cmd_name, description))
        # Custom commands from YAML config
        for cmd_name, method_name in self.config.commands.items():
            raw_entries.append((cmd_name, f"Calls {method_name}()"))
        # Agent-declared commands from decorator
        for cmd_info in self._agent_commands:
            raw_entries.append(
                (
                    cmd_info.get("command", ""),
                    cmd_info.get("description", "") or f"Calls {cmd_info.get('method_name', 'agent method')}()",
                )
            )

        commands: list[BotCommand] = []
        seen: set[str] = set()
        for raw_name, raw_desc in raw_entries:
            fallback = f"/{raw_name}" if isinstance(raw_name, str) and raw_name else "Command"
            bc = self._make_bot_command(raw_name, raw_desc, fallback_desc=fallback)
            if bc is None:
                continue
            if bc.command in seen:
                # Later definitions shadow earlier ones in the wrapper itself
                # (decorator can override a YAML mapping), but Telegram rejects
                # duplicates in a single call, so we dedupe by keeping the
                # first occurrence and warn on the collision.
                self.logger.warning(
                    "Duplicate Telegram command /%s — keeping first definition",
                    bc.command,
                )
                continue
            seen.add(bc.command)
            commands.append(bc)
        return commands

    async def register_command_menu(self) -> None:
        """Publish this bot's command menu to Telegram (setMyCommands + chat menu button).

        Idempotent and resilient: clears stale commands at the Default,
        AllPrivateChats, and AllGroupChats scopes, then batch-registers the
        full command list. Falls back to per-command registration when the
        batch call returns a 400 (one malformed entry should not blank the
        menu for everyone). Sets ``MenuButtonCommands`` so the menu button
        appears in Telegram Desktop / mobile clients. All Telegram API errors
        are caught, logged, and swallowed — a failure here must never abort
        bot startup or polling.

        Note:
            Whether to call this method is the caller's responsibility (via
            ``config.register_menu``). This method does NOT check the flag
            itself so both startup paths can remain independently testable.
        """
        try:
            bot_commands = self.get_bot_commands()
        except Exception:
            self.logger.exception("Failed to build Telegram menu commands")
            return

        if not bot_commands:
            self.logger.warning("No Telegram menu commands to register")
            return

        # Clear stale commands at every scope we might ever have written to.
        # delete_my_commands() without ``scope`` only clears the default scope.
        for scope in (
            BotCommandScopeDefault(),
            BotCommandScopeAllPrivateChats(),
            BotCommandScopeAllGroupChats(),
        ):
            try:
                await self.bot.delete_my_commands(scope=scope)
            except Exception as exc:
                # Non-fatal: the scope may simply have no commands yet.
                self.logger.debug(
                    "delete_my_commands(scope=%s) failed: %s",
                    type(scope).__name__,
                    exc,
                )

        cmd_names = [c.command for c in bot_commands]
        try:
            await self.bot.set_my_commands(bot_commands)
            registered = bot_commands
        except Exception:
            self.logger.warning(
                "Batch set_my_commands failed (%d commands: %s). " "Falling back to per-command registration.",
                len(bot_commands),
                cmd_names,
                exc_info=True,
            )
            registered = await self._register_commands_individually(bot_commands)

        try:
            await self.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        except Exception:
            self.logger.warning("Failed to set chat menu button", exc_info=True)

        self.logger.info(
            "Registered %d/%d Telegram menu commands: %s",
            len(registered),
            len(bot_commands),
            [c.command for c in registered],
        )

    async def _register_commands_individually(
        self,
        bot_commands: List[BotCommand],
    ) -> List[BotCommand]:
        """Register commands one at a time, skipping the ones Telegram rejects.

        Used as a fallback when the batch ``set_my_commands`` call returns a
        400 (one invalid entry would otherwise wipe the entire menu).

        Args:
            bot_commands: The full list of ``BotCommand`` to attempt.

        Returns:
            The subset of commands that Telegram accepted.
        """
        # Probe each command individually to isolate bad entries, then make a
        # single final batch call with all accepted commands.  The previous
        # cumulative approach ([cmd1], then [cmd1, cmd2], …) made N round trips
        # and left the menu in a half-registered state between iterations.
        accepted: List[BotCommand] = []
        for cmd in bot_commands:
            try:
                await self.bot.set_my_commands([cmd])  # probe: isolate bad entry
                accepted.append(cmd)
            except Exception:
                self.logger.warning(
                    "Skipping command '%s' (rejected by Telegram): %s",
                    cmd.command,
                    cmd.description,
                    exc_info=True,
                )

        if accepted:
            await self.bot.set_my_commands(accepted)
        return accepted

    @staticmethod
    def _parse_kwargs(text: str) -> dict:
        """Parse 'key=val key2="quoted val"' into a kwargs dict."""
        return _shared_parse_kwargs(text)

    def _is_authorized(self, chat_id: int) -> bool:
        """Check if chat is authorized to use this bot."""
        if self.config.allowed_chat_ids is None:
            return True
        return chat_id in self.config.allowed_chat_ids

    def _is_operator(self, chat_id: int) -> bool:
        """Check if a chat is an operator (has access to operator-only commands).

        Fail-closed: when operator_chat_ids is None or empty, no chat is an
        operator. This is intentionally opposite to _is_authorized's fail-open
        behavior. Gate also respects the enable_operator_commands feature toggle.

        Args:
            chat_id: Telegram chat identifier to check.

        Returns:
            True only when operator commands are enabled AND chat_id is in
            the configured operator_chat_ids allowlist.
        """
        if not getattr(self.config, "enable_operator_commands", True):
            return False
        operator_ids = getattr(self.config, "operator_chat_ids", None)
        if not operator_ids:
            return False
        return chat_id in operator_ids

    def _get_or_create_memory(self, chat_id: int) -> "ConversationMemory":
        """Get or create conversation memory for a chat."""
        if chat_id not in self.conversations:
            # Use in-memory conversation storage per chat
            from ...memory import InMemoryConversation

            self.conversations[chat_id] = InMemoryConversation()
        return self.conversations[chat_id]

    def _get_user_session(self, message: Message) -> TelegramUserSession:
        """Get or create a user session from a Telegram message."""
        tg_user = message.from_user
        tg_id = tg_user.id if tg_user else 0
        if tg_id not in self._user_sessions:
            self._user_sessions[tg_id] = TelegramUserSession(
                telegram_id=tg_id,
                telegram_username=tg_user.username if tg_user else None,
                telegram_first_name=tg_user.first_name if tg_user else None,
                telegram_last_name=tg_user.last_name if tg_user else None,
            )
        return self._user_sessions[tg_id]

    @staticmethod
    def _enrich_question(question: str, session: TelegramUserSession) -> str:
        """Attach user identity context to a question as structured metadata.

        The identity is wrapped in an ``<user_context>`` XML tag so the LLM
        reads it as metadata, not as a user utterance. The previous format
        (``-- I am -- name: X, telegram: @Y``) matched the role-impersonation
        pattern that prompt-injection classifiers flag on every message.

        When the user has connected Jira via ``/connect_jira``, the Jira
        identity is surfaced in a sibling ``<jira>`` block so the LLM
        understands that tickets / assignments belong to the connected
        Atlassian account, not the primary Navigator login.
        """
        parts = []
        name = session.display_name
        if name:
            parts.append(f"name: {name}")
        if session.nav_email:
            parts.append(f"email: {session.nav_email}")
        elif session.telegram_username:
            parts.append(f"telegram: @{session.telegram_username}")

        jira_parts = []
        if session.jira_account_id:
            jira_parts.append(f"<account_id>{session.jira_account_id}</account_id>")
        if session.jira_email:
            jira_parts.append(f"<email>{session.jira_email}</email>")
        if session.jira_display_name:
            jira_parts.append(f"<display_name>{session.jira_display_name}</display_name>")

        if not parts and not jira_parts:
            return question
        identity = "\n".join(parts)
        if identity:
            identity = f"\n{identity}\n"
        jira_block = f'<jira>{"".join(jira_parts)}</jira>' if jira_parts else ""
        return f"{question}\n\n" f'<user_context source="telegram">{identity}{jira_block}</user_context>'

    # ─── FEAT-120: Message ID cache helpers ──────────────────────────────

    def _cache_message_id(self, chat_id: int, message_id: int, text: str) -> None:
        """Store a message_id → text snippet in the per-chat cache.

        Enforces a per-chat limit of 100 entries with FIFO eviction so the
        cache does not grow without bound for long-running bots.

        Args:
            chat_id: Telegram chat identifier.
            message_id: The message's Telegram message_id.
            text: The message text or description (truncated to 200 chars).
        """
        if chat_id not in self._message_id_cache:
            self._message_id_cache[chat_id] = {}
        cache = self._message_id_cache[chat_id]
        cache[message_id] = (text or "")[:200]
        # Evict oldest entry when over limit (dict preserves insertion order, Python 3.7+)
        if len(cache) > 100:
            oldest_key = next(iter(cache))
            del cache[oldest_key]

    async def _store_telegram_metadata(
        self,
        memory: Any,
        user_id: str,
        session_id: str,
        user_message_id: int,
        bot_message_id: int,
    ) -> None:
        """Inject Telegram message IDs into the latest ConversationTurn metadata.

        Retrieves the most recent turn from conversation memory and writes
        ``telegram_message_id`` and ``telegram_bot_message_id`` into its
        ``metadata`` dict.  Handles gracefully: missing history, empty turns,
        or memory backends that don't persist mutations in-place (Redis).

        Args:
            memory: ConversationMemory instance for this chat.
            user_id: The user's identifier string.
            session_id: The conversation session identifier.
            user_message_id: The Telegram message_id of the user's message.
            bot_message_id: The Telegram message_id of the bot's response.
        """
        try:
            history = await memory.get_history(user_id, session_id)
            if history and history.turns:
                last_turn = history.turns[-1]
                last_turn.metadata["telegram_message_id"] = user_message_id
                last_turn.metadata["telegram_bot_message_id"] = bot_message_id
        except Exception:
            self.logger.debug(
                "Could not store Telegram message IDs in turn metadata",
                exc_info=True,
            )

    def _extract_reply_context(self, message: Message) -> str:
        """Extract reply-to message content and wrap in XML for context injection.

        When a user replies to a specific message, this method builds a
        ``<reply_context>text</reply_context>\\n`` XML block containing the
        original message text.  This block should be prepended to the user's
        question BEFORE calling ``_enrich_question`` so the LLM sees it as
        metadata before the ``<user_context>`` block.

        Args:
            message: The incoming aiogram Message that may contain a
                ``reply_to_message`` reference.

        Returns:
            A ``"<reply_context>…</reply_context>\\n"`` string, or ``""`` if:
            - ``config.enable_reply_context`` is False
            - The message is not a reply (``reply_to_message`` is None)
        """
        if not self.config.enable_reply_context:
            return ""
        reply = message.reply_to_message
        if reply is None:
            return ""

        chat_id = message.chat.id
        reply_id = reply.message_id

        # Fast path: check in-memory cache first
        cached = self._message_id_cache.get(chat_id, {}).get(reply_id)
        if cached:
            original_text = cached
        elif reply.text:
            original_text = reply.text
        elif reply.caption:
            original_text = reply.caption
        elif reply.voice:
            original_text = "[Voice message]"
        elif reply.document:
            fname = reply.document.file_name or "unknown"
            original_text = f"[Document: {fname}]"
        else:
            original_text = "[Media message]"

        # Truncate to 200 chars
        if len(original_text) > 200:
            original_text = original_text[:197] + "..."

        return f"<reply_context>{original_text}</reply_context>\n"

    @staticmethod
    def _resolve_bot_id(bot: Bot, config: "TelegramAgentConfig") -> Optional[str]:
        """Return the bot's non-secret numeric id (token prefix before ``:``).

        Prefers aiogram's :pyattr:`Bot.id` (parsed from the token, no network
        call) and falls back to parsing ``config.bot_token``. Returns ``None``
        when neither is available so callers degrade to the env default.
        """
        try:
            bot_id = getattr(bot, "id", None)
            # aiogram's Bot.id is always an int (parsed from the token). The
            # int check also rejects MagicMock attributes in tests so we fall
            # through to parsing config.bot_token instead.
            if isinstance(bot_id, int):
                return str(bot_id)
        except Exception:  # noqa: BLE001 - id may raise if token is malformed
            pass
        token = getattr(config, "bot_token", None)
        if isinstance(token, str) and ":" in token:
            return token.split(":", 1)[0]
        return None

    @staticmethod
    def _build_permission_context(
        session: TelegramUserSession,
        chat_id: Optional[int] = None,
        bot_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> Any:
        """Construct a ``PermissionContext`` scoped to this Telegram user.

        This legacy agent/tool context keeps the Telegram id as its session
        ``user_id`` for backward compatibility. Connection service calls use
        :meth:`_connection_permission_context` instead, keyed by the resolved
        Navigator principal. Credential storage no longer derives from this
        context's raw Telegram id.

        When *chat_id* is supplied it is added to ``extra['chat_id']`` so
        downstream tools (e.g. :class:`~parrot.tools.reminder.ReminderToolkit`)
        can deliver notifications back to the same conversation the user
        is in — not the user's DM, which is unreachable for groups or for
        users who never opened a private chat with the bot.

        When *bot_id* is supplied it is added to ``extra['telegram_bot_id']``
        so a scheduled reminder is later delivered through the *same* bot the
        user talked to, rather than the global ``TELEGRAM_BOT_TOKEN`` env
        default (which, in a multi-bot deployment, is the wrong bot and lands
        the message on a default channel).

        Imported lazily to keep the Telegram wrapper importable without
        ``parrot.auth.permission`` on the path (older deployments).
        """
        try:
            from parrot.auth.permission import PermissionContext, UserSession
        except ImportError:
            return None
        user_session = UserSession(
            user_id=str(session.telegram_id),
            tenant_id=tenant_id or "default",
            roles=frozenset(),
        )
        extra: Dict[str, Any] = {
            "telegram_id": session.telegram_id,
        }
        if chat_id is not None:
            extra["chat_id"] = chat_id
        if bot_id is not None:
            # Non-secret bot id so ReminderToolkit can persist it and
            # deliver_reminder can resolve the originating bot's token.
            extra["telegram_bot_id"] = bot_id
        if session.nav_user_id:
            extra["nav_user_id"] = session.nav_user_id
        if session.jira_account_id:
            extra["jira_account_id"] = session.jira_account_id
        if session.o365_access_token:
            extra["o365_access_token"] = session.o365_access_token
        if session.o365_id_token:
            extra["o365_id_token"] = session.o365_id_token
        if session.o365_provider:
            extra["o365_provider"] = session.o365_provider
        return PermissionContext(
            session=user_session,
            channel="telegram",
            extra=extra,
        )

    def _build_user_context(self, session: TelegramUserSession) -> UserContext:
        """Build an agnostic :class:`UserContext` from a Telegram session.

        Keeps the per-user initialization hook (``post_login``) and
        factory (``clone_for_user``) decoupled from the Telegram-specific
        session object so the same agent code works under any wrapper.
        """
        metadata: Dict[str, Any] = {
            "telegram_id": session.telegram_id,
        }
        if session.telegram_username:
            metadata["telegram_username"] = session.telegram_username
        if session.nav_user_id:
            metadata["nav_user_id"] = session.nav_user_id
        if session.jira_account_id:
            metadata["jira_account_id"] = session.jira_account_id
        if session.jira_cloud_id:
            metadata["jira_cloud_id"] = session.jira_cloud_id
        if self.config.tenant:
            metadata["tenant"] = self.config.tenant
        return UserContext(
            channel="telegram",
            user_id=session.user_id,
            display_name=session.display_name,
            email=session.nav_email or session.jira_email,
            session_id=session.session_id,
            metadata=metadata,
        )

    async def _initialize_user_context(
        self,
        session: TelegramUserSession,
        message: Optional[Message] = None,
    ) -> None:
        """Eagerly build per-user agent/tool state and run ``post_login``.

        Runs once per user (guarded by ``session.post_login_ran``). Called
        from the auth success paths so any delay from the agent's
        ``post_login`` hook (e.g. priming a Jira client) is absorbed at
        login time rather than blocking the user's first question.

        In ``singleton_agent=True`` mode this clones the shared agent's
        ``ToolManager`` into ``session.tool_manager``.
        In ``singleton_agent=False`` mode it calls
        ``self.agent.clone_for_user(user_context)`` and stores the
        resulting agent on ``session.user_agent``.

        A typing indicator is shown if ``message`` is provided so the
        user sees activity while initialization runs.
        """
        if session.post_login_ran:
            return

        user_context = self._build_user_context(session)
        typing_task: Optional[asyncio.Task] = None
        chat_id = message.chat.id if message else None
        if chat_id is not None:
            typing_task = asyncio.create_task(self._typing_indicator(chat_id))

        try:
            if self.config.singleton_agent:
                # Per-user ToolManager clone off the shared agent.
                base_tm = getattr(self.agent, "tool_manager", None)
                if base_tm is not None and hasattr(base_tm, "clone"):
                    session.tool_manager = base_tm.clone()
                else:
                    self.logger.warning(
                        "Agent %r has no cloneable tool_manager; falling back "
                        "to the shared instance (credentials may leak across "
                        "users).",
                        getattr(self.agent, "name", self.agent.__class__.__name__),
                    )
                target_agent = self.agent
            else:
                # Full per-user agent instance.
                session.user_agent = await self.agent.clone_for_user(user_context)
                target_agent = session.user_agent

            # Run the user-initialization hook against the correct agent
            # so any toolkit binding happens on the per-user surface.
            try:
                await target_agent.post_login(user_context)
            except NotImplementedError:
                # Default no-op contract — nothing to do.
                pass
            except Exception:  # noqa: BLE001
                self.logger.exception(
                    "post_login hook raised for user %s; continuing with " "best-effort isolation.",
                    session.user_id,
                )

            # Rehydrate any MCP servers the user had previously attached
            # via /add_mcp so a process restart or a fresh conversation
            # doesn't require re-issuing the command. Failures are logged
            # per-server inside the helper — initialization must not be
            # aborted just because one stored server is unreachable.
            user_tm = self._get_user_tool_manager(session)
            if user_tm is not None:
                try:
                    from .mcp_commands import rehydrate_user_mcp_servers

                    count = await rehydrate_user_mcp_servers(user_tm, f"tg:{session.telegram_id}")
                    if count:
                        self.logger.info(
                            "Rehydrated %d MCP server(s) for tg:%s",
                            count,
                            session.telegram_id,
                        )
                except Exception:  # noqa: BLE001
                    self.logger.exception(
                        "MCP rehydration failed for tg:%s (continuing)",
                        session.telegram_id,
                    )

            session.post_login_ran = True
        finally:
            if typing_task is not None:
                typing_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await typing_task

    async def _ask_with_auth_requirements(
        self,
        ask: Callable[[], Awaitable[Any]],
    ) -> Tuple[Any, List["AuthRequiredPayload"]]:
        """Run one ask inside a fresh needs-auth collector."""
        from parrot.auth.pending import collect_auth_requirements

        with collect_auth_requirements() as pending:
            response = await ask()
        return response, list(pending)

    async def _send_auth_prompts(
        self,
        message: Message,
        session: TelegramUserSession,
        pending: Sequence["AuthRequiredPayload"],
    ) -> None:
        """Send one connection prompt per provider after the agent reply.

        The reply is already delivered when this runs, so a prompt failure is logged and never
        turned into an error message for a turn that succeeded.
        """
        if not pending or message.chat.type != ChatType.PRIVATE:
            return
        try:
            await self._deliver_auth_prompts(message, session, pending)
        except Exception:  # noqa: BLE001 - best-effort follow-up after a delivered reply
            self.logger.warning("Could not send connection prompts for tg:%s", session.telegram_id, exc_info=True)

    async def _deliver_auth_prompts(
        self,
        message: Message,
        session: TelegramUserSession,
        pending: Sequence["AuthRequiredPayload"],
    ) -> None:
        """Build and send the per-provider prompts for ``pending`` (see ``_send_auth_prompts``)."""
        from parrot.integrations.telegram.connection_commands import LOGIN_FIRST, render_connect_outcome

        await self._ensure_principal_link(session)
        principal = await principal_for_session(session, tenant_id=self.config.tenant)
        if principal is None:
            await message.answer(LOGIN_FIRST, parse_mode=None)
            return

        grouped: Dict[str, Dict[str, Any]] = {}
        for requirement in pending:
            provider = requirement.provider
            provider_group = grouped.setdefault(provider, {"scopes": set(), "device": None})
            provider_group["scopes"].update(requirement.scopes)
            if (
                provider_group["device"] is None
                and requirement.auth_kind == "device_code"
                and requirement.user_code
                and requirement.verification_uri
            ):
                provider_group["device"] = requirement

        for provider in sorted(grouped):
            provider_group = grouped[provider]
            device = provider_group["device"]
            if device is not None:
                await message.answer(
                    f"To connect {provider}, visit {device.verification_uri} and enter code {device.user_code}.",
                    parse_mode=None,
                )
                continue

            outcome = await self._connection_commands.connect(
                principal,
                provider,
                extra_state={"chat_id": message.chat.id, "bot_id": self._bot_id},
                permission_context=self._connection_permission_context(session, principal),
                scopes=sorted(provider_group["scopes"]),
            )
            text, reply_markup = render_connect_outcome(outcome)
            await message.answer(text, reply_markup=reply_markup, parse_mode=None)

    async def _invoke_agent(
        self,
        session: TelegramUserSession,
        question: str,
        *,
        memory: Any,
        output_mode: OutputMode = OutputMode.TELEGRAM,
        message: Optional[Message] = None,
        attachments: Optional[List[str]] = None,
    ) -> Tuple[Any, List["AuthRequiredPayload"]]:
        """Call ``agent.ask`` with per-user ToolManager/agent isolation.

        In ``singleton_agent=True`` the user's clone is bound as the shared
        agent's ``tool_manager`` for this call only (``local_attributes``), so
        other callers of the agent keep its own tools; ``self._agent_lock``
        still serializes messages for this wrapper. In ``singleton_agent=False``
        the per-user agent is invoked directly — no binding, no lock.

        The permission_context and enriched question are built here so
        the two call sites (private DM and group mention) stay in sync.

        Args:
            session: The current user's Telegram session.
            question: The user's message text (may include reply context prefix).
            memory: Conversation memory for this chat.
            output_mode: Controls response formatting.
            message: The raw aiogram Message (optional, for context).
            attachments: Optional list of local file paths to forward to
                ``agent.ask()`` so downstream tools can access the files.
        """
        await self._ensure_principal_link(session)
        if attachments:
            self.logger.debug(
                "Chat %s: _invoke_agent received attachments: %s",
                session.telegram_id,
                attachments,
            )

        agent, user_tm = await self._resolve_agent_for_request(session, message=message)
        chat_id = message.chat.id if message is not None else None
        permission_context = self._build_permission_context(
            session,
            chat_id=chat_id,
            bot_id=self._bot_id,
            tenant_id=self.config.tenant,
        )
        enriched = self._enrich_question(question, session)

        timeout = self.config.agent_timeout

        if self.config.singleton_agent and user_tm is not None:
            async with self._agent_lock:
                # Bound for this call only: other callers of the shared agent and its clients (a model-switching
                # secondary included) keep their tools.
                with local_attributes(*tool_manager_targets(agent)):
                    agent.tool_manager = user_tm
                    if user_tm.tool_count() > 0:
                        agent.enable_tools = True
                    with contextlib.suppress(Exception):
                        agent.sync_tools()
                    if attachments:
                        self.logger.debug(
                            "Chat %s: forwarding attachments to agent.ask (singleton): %s",
                            session.telegram_id,
                            attachments,
                        )
                    # wait_for bounds the lock hold time — without this, a
                    # hung tool call (e.g. requests without timeout) would
                    # pin this lock forever and freeze every Telegram user.
                    return await self._ask_with_auth_requirements(
                        lambda: asyncio.wait_for(
                            agent.ask(
                                enriched,
                                user_id=session.user_id,
                                session_id=session.session_id,
                                memory=memory,
                                output_mode=output_mode,
                                permission_context=permission_context,
                                tenant=self.config.tenant,
                                attachments=attachments,
                            ),
                            timeout=timeout,
                        )
                    )

        # Per-user agent mode (or singleton fallback with no cloneable TM):
        # no shared mutation, so no lock required.
        if attachments:
            self.logger.debug(
                "Chat %s: forwarding attachments to agent.ask (per-user): %s",
                session.telegram_id,
                attachments,
            )
        return await self._ask_with_auth_requirements(
            lambda: asyncio.wait_for(
                agent.ask(
                    enriched,
                    user_id=session.user_id,
                    session_id=session.session_id,
                    memory=memory,
                    output_mode=output_mode,
                    permission_context=permission_context,
                    tenant=self.config.tenant,
                    attachments=attachments,
                ),
                timeout=timeout,
            )
        )

    async def _resolve_agent_for_request(
        self,
        session: TelegramUserSession,
        message: Optional[Message] = None,
    ) -> Tuple["AbstractBot", Optional[Any]]:
        """Return the (agent, per-user ToolManager) tuple for this call.

        Lazily runs ``_initialize_user_context`` if the user authenticated
        but the eager hook did not fire (defensive — e.g., users who were
        already authenticated before this change rolled out).

        Returns:
            ``(agent, tool_manager)`` where ``tool_manager`` is the
            cloned per-user manager in singleton mode (the caller must
            swap it in before ``agent.ask``) or ``None`` in full-clone
            mode (``agent`` is already user-scoped).
        """
        if not session.post_login_ran:
            await self._initialize_user_context(session, message=message)

        if self.config.singleton_agent:
            return self.agent, session.tool_manager
        return (session.user_agent or self.agent), None

    async def _check_authentication(self, message: Message) -> bool:
        """
        Check if user is authenticated if force_authentication is enabled.

        Returns:
            True if authenticated or auth not forced.
            False if not authenticated and auth is forced.
        """
        if not self.config.force_authentication:
            return True

        session = self._get_user_session(message)
        if session.authenticated:
            return True

        await message.answer("⛔ You must sign in with /login to talk to me.")
        return False

    def _get_deeplink_resume(self):
        """Lazily construct the A2UI deep-link resume helper.

        Returns None when Redis is unavailable (deep links degrade silently).
        """
        if hasattr(self, "_deeplink_resume"):
            return self._deeplink_resume
        redis = self.app.get("redis") if self.app else None
        if redis is None:
            self._deeplink_resume = None
            return None
        from parrot.outputs.a2ui.deeplink import DeepLinkService
        from parrot.integrations.a2ui_resume import ChannelDeepLinkResume

        service = DeepLinkService(redis)
        self._deeplink_resume = ChannelDeepLinkResume(service, channel="telegram", logger=self.logger)
        return self._deeplink_resume

    async def _handle_deeplink_resume(self, message: Message, token: str) -> bool:
        """Consume an A2UI deep-link token and inject the action into the original session.

        Telegram only ever resumes via a deep link (no Adaptive Cards submit path,
        unlike Teams) — the structured message injected into the session is built by
        ``parrot.integrations.a2ui_resume.build_structured_message``:
        ``{"type": "a2ui_action", "action": <v1.0 action envelope>}`` (FEAT-470 G6),
        the same tag/shape the Teams Adaptive Cards ``a2ui_action`` submit branch
        expects (TASK-2545), so both ends of the pipe agree on one wire contract.

        Returns True if the deep link was handled (success or error), False if the
        caller should fall through to normal /start behavior.
        """
        chat_id = message.chat.id
        resume_helper = self._get_deeplink_resume()
        if resume_helper is None:
            self.logger.warning(
                "A2UI deep-link token received but Redis is unavailable; " "falling back to normal /start."
            )
            return False

        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        try:
            session = self._get_user_session(message)
            memory = self._get_or_create_memory(chat_id)
            pending: List["AuthRequiredPayload"] = []

            async def inject(*, session_id, user_id, agent_id, query):
                session.session_id = session_id
                response, collected = await self._invoke_agent(session, query, memory=memory, message=message)
                pending.extend(collected)
                return response

            outcome = await resume_helper.resume(token, inject=inject)
            typing_task.cancel()

            if outcome["ok"]:
                parsed = self._parse_response(outcome["result"])
                await self._send_parsed_response(message, parsed)
                await self._send_auth_prompts(message, session, pending)
            else:
                await message.answer(outcome["reply"])
        except Exception as exc:
            typing_task.cancel()
            self.logger.error("A2UI deep-link resume failed: %s", exc, exc_info=True)
            await message.answer("Something went wrong resuming your action. Please try again.")
        return True

    async def handle_start(self, message: Message) -> None:
        """Handle /start command with welcome message."""
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        # A2UI deep-link resume: /start <token> (Telegram deep-link start parameter)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1:
            token = parts[1].strip()
            if token and await self._handle_deeplink_resume(message, token):
                return

        # Clear any existing conversation
        if chat_id in self.conversations:
            del self.conversations[chat_id]

        welcome = self.config.welcome_message or (
            f"👋 Hello! I'm {self.config.name}, your AI assistant.\n\n"
            f"Send me a message and I'll help you out!\n"
            f"Use /clear to reset our conversation."
        )
        await message.answer(welcome)

    async def handle_clear(self, message: Message) -> None:
        """Handle /clear command to reset conversation memory."""
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if chat_id in self.conversations:
            del self.conversations[chat_id]

        await message.answer("🔄 Conversation cleared. Starting fresh!")

    async def handle_help(self, message: Message) -> None:
        """Handle /help command — briefing description with available options."""
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        agent_desc = getattr(self.agent, "description", "") or ""
        help_text = f"📚 *{self.config.name}*\n"
        if agent_desc:
            help_text += f"{agent_desc}\n"
        help_text += (
            "\n*Built-in Commands:*\n"
            "/start - Start conversation\n"
            "/help - Show this help message\n"
            "/whoami - Agent name and description\n"
            "/commands - List all available commands\n"
            "/clear - Reset conversation memory\n"
            "/tool <name> [args] - Call a tool by name\n"
            "/skill <name> [args] - Invoke a skill by name\n"
            "/function <method> [key=val ...] - Call agent method\n"
            "/question <text> - Ask the LLM directly (no tools)\n"
            "/call <method> [args] - Call agent method (legacy)\n"
        )

        # Add custom commands if any
        if self.config.commands:
            help_text += "\n*Custom Commands:*\n"
            for cmd_name, method_name in self.config.commands.items():
                help_text += f"/{cmd_name} - Calls {method_name}()\n"

        # Agent-declared commands
        if self._agent_commands:
            help_text += "\n*Agent Commands:*\n"
            for cmd_info in self._agent_commands:
                help_text += f"/{cmd_info['command']} - {cmd_info['description']}\n"

        # Operator commands — visible only to operators (FEAT-210)
        if getattr(self.config, "enable_operator_commands", True) and self._is_operator(chat_id):
            help_text += (
                "\n*Operator Commands:*\n"
                "/health - Heartbeat liveness\n"
                "/status - Harness status (heartbeat + sub-agents)\n"
                "/context - Conversation shaping context\n"
                "/memory - Recent conversation turns\n"
                "/mission - Heartbeat mission (read-only)\n"
                "/model - Agent model and provider (read-only)\n"
                "/thread <task> - Fork task to ephemeral sub-agent\n"
            )

        help_text += "\nSend any message directly for a conversation with the agent."

        await self._send_safe_message(message, help_text)

    def _get_callable_methods(self) -> list:
        """Get list of public callable methods on the agent."""
        methods = []
        for name in dir(self.agent):
            if name.startswith("_"):
                continue
            attr = getattr(self.agent, name, None)
            if callable(attr) and asyncio.iscoroutinefunction(attr):
                methods.append(name)
        return sorted(methods)

    async def handle_call(self, message: Message) -> None:
        """Handle /call command to invoke an agent method."""
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        # Parse command: /call method_name arg1 arg2 ...
        text = message.text or ""
        parts = text.split(maxsplit=2)  # ["/call", "method", "args..."]

        if len(parts) < 2:
            await message.answer("Usage: /call <method_name> [arguments]\n\n" "Example: /call custom_report Q4 2024")
            return

        method_name = parts[1]
        args_text = parts[2] if len(parts) > 2 else ""

        await self._execute_agent_method(message, method_name, args_text)

    async def handle_whoami(self, message: Message) -> None:
        """Handle /whoami — returns agent name and description."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        agent_name = getattr(self.agent, "name", self.config.name)
        agent_desc = getattr(self.agent, "description", "") or "No description available."
        agent_id = getattr(self.agent, "agent_id", "") or ""
        model = getattr(self.agent, "model", "") or ""

        text = f"🤖 *{agent_name}*\n"
        if agent_id:
            text += f"ID: `{agent_id}`\n"
        text += f"\n{agent_desc}\n"
        if model:
            text += f"\nModel: `{model}`\n"

        # Tools count
        if hasattr(self.agent, "get_tools_count"):
            text += f"Tools: {self.agent.get_tools_count()}\n"

        # User identity
        session = self._get_user_session(message)
        text += "\n👤 *Your Identity:*\n"
        text += f"Name: {session.display_name}\n"
        text += f"User ID: `{session.user_id}`\n"
        if session.authenticated:
            text += "Status: ✅ Authenticated\n"
        elif self._auth_strategy:
            text += "Status: 🔓 Not authenticated (use /login)\n"

        await self._send_safe_message(message, text)

    async def handle_commands(self, message: Message) -> None:
        """Handle /commands — list all registered commands and functions."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        text = f"📋 *{self.config.name} — Commands*\n\n"

        # Built-in commands
        text += "*Built-in:*\n"
        for bc in self.get_bot_commands():
            text += f"/{bc.command} - {bc.description}\n"

        # Available tools (for /tool)
        if hasattr(self.agent, "get_available_tools"):
            tools = self.agent.get_available_tools()
            if tools:
                text += f"\n*Tools (/tool):* {len(tools)} available\n"
                for tool_name in tools[:15]:
                    text += f"• `{tool_name}`\n"
                if len(tools) > 15:
                    text += f"... and {len(tools) - 15} more\n"

        # Available skills (for /skill)
        skills = self._list_agent_skills()
        if skills:
            text += f"\n*Skills (/skill):* {len(skills)} available\n"
            for skill in skills[:15]:
                triggers = ", ".join(skill["triggers"]) if skill["triggers"] else ""
                suffix = f" ({triggers})" if triggers else ""
                text += f"• `{skill['name']}`{suffix}\n"
            if len(skills) > 15:
                text += f"... and {len(skills) - 15} more\n"

        # Callable methods (for /function)
        callable_methods = self._get_callable_methods()
        if callable_methods:
            text += f"\n*Methods (/function):* {len(callable_methods)} available\n"
            for method in callable_methods[:15]:
                text += f"• `{method}`\n"
            if len(callable_methods) > 15:
                text += f"... and {len(callable_methods) - 15} more\n"

        await self._send_safe_message(message, text)

    async def handle_tool(self, message: Message) -> None:
        """Handle /tool <name> [args] — invoke a tool by name."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        text = message.text or ""
        parts = text.split(maxsplit=2)  # ["/tool", "tool_name", "args..."]

        if len(parts) < 2:
            # Show available tools
            tools = []
            if hasattr(self.agent, "get_available_tools"):
                tools = self.agent.get_available_tools()
            usage = "Usage: /tool <tool_name> [arguments]\n\n"
            if tools:
                usage += "Available tools:\n"
                for t in tools[:20]:
                    usage += f"• `{t}`\n"
                if len(tools) > 20:
                    usage += f"... and {len(tools) - 20} more\n"
            else:
                usage += "No tools registered on this agent.\n"
            await message.answer(usage, parse_mode=None)
            return

        tool_name = parts[1]
        args_text = parts[2] if len(parts) > 2 else ""

        # Check tool exists
        if not hasattr(self.agent, "tool_manager") or not self.agent.tool_manager:
            await message.answer("❌ No tool manager available on this agent.")
            return

        tool = self.agent.tool_manager.get_tool(tool_name)
        if not tool:
            await message.answer(
                f"❌ Tool `{tool_name}` not found.\n" f"Use /tool without arguments to see available tools."
            )
            return

        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        try:
            session = self._get_user_session(message)
            self.logger.info("Chat %s: Calling tool %s(%s)", chat_id, tool_name, args_text)
            # Use agent.ask to let the LLM invoke the tool properly
            question = (
                f"Use the tool `{tool_name}` with the following input: {args_text}"
                if args_text
                else f"Use the tool `{tool_name}`"
            )
            with telegram_chat_scope(chat_id):
                response, pending = await self._ask_with_auth_requirements(
                    lambda: self.agent.ask(
                        question,
                        output_mode=OutputMode.TELEGRAM,
                    )
                )
            typing_task.cancel()
            parsed = self._parse_response(response)
            await self._send_parsed_response(message, parsed, prefix=f"🔧 *{tool_name}* result:\n\n")
            await self._send_auth_prompts(message, session, pending)
        except Exception as e:
            typing_task.cancel()
            self.logger.error("Error calling tool %s: %s", tool_name, e, exc_info=True)
            await message.answer(f"❌ Error calling tool `{tool_name}`: {str(e)[:200]}")
        finally:
            typing_task.cancel()

    def _list_agent_skills(self) -> list[dict]:
        """Collect skills declared via ``SkillRegistryMixin``.

        Merges file-based skills (``agent._skill_file_registry``) and
        DB-backed skills (``agent._skill_registry``) into a single, de-duplicated
        list of ``{"name", "description", "triggers", "source"}`` dicts. File
        skills win on name collisions because they expose richer ``/trigger``
        metadata.

        Returns:
            List of skill descriptor dicts (possibly empty).
        """
        skills: list[dict] = []
        seen: set[str] = set()

        # File-based skills (SkillFileRegistry) — eager, synchronous listing.
        view_fn = getattr(self.agent, "current_skill_view", None)
        try:
            file_registry = view_fn(self.config.tenant) if callable(view_fn) else None
        except ValueError as exc:
            self.logger.debug("Failed to resolve tenant skill view: %s", exc)
            return skills
        if file_registry is None:
            file_registry = getattr(self.agent, "_skill_file_registry", None)
        if file_registry is not None and hasattr(file_registry, "list_skills"):
            try:
                for skill in file_registry.list_skills():
                    if skill.name in seen:
                        continue
                    seen.add(skill.name)
                    skills.append(
                        {
                            "name": skill.name,
                            "description": getattr(skill, "description", "") or "",
                            "triggers": list(getattr(skill, "triggers", []) or []),
                            "source": "file",
                        }
                    )
            except Exception as exc:  # pragma: no cover - defensive
                self.logger.debug("Failed to list file skills: %s", exc)

        # DB-backed skills (SkillRegistry) — in-memory ``_skills`` index, if any.
        registry = getattr(self.agent, "_skill_registry", None)
        cached = getattr(registry, "_skills", None) if registry else None
        if isinstance(cached, dict):
            for entry in cached.values():
                name = getattr(getattr(entry, "metadata", None), "name", None)
                if not name or name in seen:
                    continue
                seen.add(name)
                meta = entry.metadata
                skills.append(
                    {
                        "name": name,
                        "description": getattr(meta, "description", "") or "",
                        "triggers": list(getattr(meta, "triggers", []) or []),
                        "source": "registry",
                    }
                )

        return skills

    async def _resolve_skill_definition(self, name: str):
        """Resolve a file-based ``SkillDefinition`` by name or trigger.

        Tries an exact name match first, then a trigger match (with or without a
        leading ``/``). Returns ``None`` when no file skill matches.
        """
        view_fn = getattr(self.agent, "current_skill_view", None)
        try:
            file_registry = view_fn(self.config.tenant) if callable(view_fn) else None
        except ValueError as exc:
            self.logger.debug("Failed to resolve tenant skill view: %s", exc)
            return None
        if file_registry is None:
            file_registry = getattr(self.agent, "_skill_file_registry", None)
        if file_registry is None:
            return None

        skill = None
        if hasattr(file_registry, "get_by_name"):
            skill = file_registry.get_by_name(name)
        if skill is None and hasattr(file_registry, "get"):
            trigger = name if name.startswith("/") else f"/{name}"
            skill = file_registry.get(trigger)
        return skill

    async def handle_skill(self, message: Message) -> None:
        """Handle /skill <name> [args] — invoke a skill by name.

        Skills are behavioral instructions declared via ``SkillRegistryMixin``
        (file-based and/or DB-backed). Invoking a skill loads its body and runs
        the agent with that skill active so the instruction shapes the reply.
        """
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        text = message.text or ""
        parts = text.split(maxsplit=2)  # ["/skill", "skill_name", "args..."]

        skills = self._list_agent_skills()

        if len(parts) < 2:
            # Show available skills.
            usage = "Usage: /skill <skill_name> [arguments]\n\n"
            if skills:
                usage += "Available skills:\n"
                for s in skills[:20]:
                    triggers = ", ".join(s["triggers"]) if s["triggers"] else ""
                    suffix = f" ({triggers})" if triggers else ""
                    usage += f"• `{s['name']}`{suffix}\n"
                if len(skills) > 20:
                    usage += f"... and {len(skills) - 20} more\n"
            else:
                usage += "No skills registered on this agent.\n"
            await message.answer(usage, parse_mode=None)
            return

        skill_name = parts[1]
        args_text = parts[2] if len(parts) > 2 else ""

        # Resolve a file-based skill first (richest activation path).
        skill_def = await self._resolve_skill_definition(skill_name)

        # Fall back to a DB-backed skill body when no file skill matched.
        db_skill_body: Optional[str] = None
        if skill_def is None:
            registry = getattr(self.agent, "_skill_registry", None)
            if registry is not None:
                try:
                    listed = await registry.list_skills()
                    match = next(
                        (s for s in listed if s.get("name", "").lower() == skill_name.lower()),
                        None,
                    )
                    if match:
                        db_skill_body = await registry.read_skill(match["skill_id"])
                except Exception as exc:
                    self.logger.debug("DB skill lookup failed: %s", exc)

        if skill_def is None and db_skill_body is None:
            await message.answer(
                f"❌ Skill `{skill_name}` not found.\n" f"Use /skill without arguments to see available skills."
            )
            return

        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        try:
            session = self._get_user_session(message)
            self.logger.info("Chat %s: Invoking skill %s(%s)", chat_id, skill_name, args_text)
            question = args_text or (f"Apply the '{skill_name}' skill.")
            with telegram_chat_scope(chat_id):
                if skill_def is not None:
                    # Activate the file skill so its body is injected as a
                    # transient prompt layer for this single ask().
                    set_active_skill(skill_def)
                    response, pending = await self._ask_with_auth_requirements(
                        lambda: self.agent.ask(
                            question,
                            output_mode=OutputMode.TELEGRAM,
                            tenant=self.config.tenant,
                        )
                    )
                else:
                    # DB-backed skill: prepend the skill body as instruction.
                    framed = f"Follow these skill instructions:\n\n{db_skill_body}\n\n" f"User request: {question}"
                    response, pending = await self._ask_with_auth_requirements(
                        lambda: self.agent.ask(
                            framed,
                            output_mode=OutputMode.TELEGRAM,
                        )
                    )
            typing_task.cancel()
            parsed = self._parse_response(response)
            await self._send_parsed_response(message, parsed, prefix=f"🧠 *{skill_name}* skill:\n\n")
            await self._send_auth_prompts(message, session, pending)
        except Exception as e:
            typing_task.cancel()
            self.logger.error("Error invoking skill %s: %s", skill_name, e, exc_info=True)
            await message.answer(f"❌ Error invoking skill `{skill_name}`: {str(e)[:200]}")
        finally:
            typing_task.cancel()

    async def handle_function(self, message: Message) -> None:
        """Handle /function <method> [key=val ...] — invoke agent method with kwargs."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        text = message.text or ""
        parts = text.split(maxsplit=2)  # ["/function", "method", "key=val ..."]

        if len(parts) < 2:
            await message.answer(
                "Usage: /function <method_name> [key=val ...]\n\n"
                "Examples:\n"
                "/function create_ticket summary=Bug description=Crash\n"
                "/function search_all_tickets\n\n"
                "Use /commands to see available methods."
            )
            return

        method_name = parts[1]
        args_text = parts[2] if len(parts) > 2 else ""

        # Check if method exists
        if not hasattr(self.agent, method_name):
            await message.answer(f"❌ Method `{method_name}` not found on agent.")
            return

        method = getattr(self.agent, method_name)
        if not callable(method):
            await message.answer(f"❌ `{method_name}` is not callable.")
            return
        from parrot.integrations.core.queued import queued_spec_of

        spec = queued_spec_of(method)
        if spec is not None:
            await message.answer(f"Use /{spec.command} — it runs in the background.")
            return

        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        try:
            self.logger.info("Chat %s: /function %s(%s)", chat_id, method_name, args_text)

            kwargs = self._parse_kwargs(args_text)

            if asyncio.iscoroutinefunction(method):
                result = await method(**kwargs) if kwargs else await method()
            else:
                result = method(**kwargs) if kwargs else method()

            typing_task.cancel()
            parsed = self._parse_response(result)
            await self._send_parsed_response(message, parsed, prefix=f"✅ *{method_name}* result:\n\n")
        except Exception as e:
            typing_task.cancel()
            self.logger.error("Error in /function %s: %s", method_name, e, exc_info=True)
            await message.answer(f"❌ Error calling {method_name}: {str(e)[:200]}")
        finally:
            typing_task.cancel()

    async def handle_question(self, message: Message) -> None:
        """Handle /question <text> — pure LLM query without tools."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        text = message.text or ""
        parts = text.split(maxsplit=1)
        question = parts[1] if len(parts) > 1 else ""

        if not question:
            await message.answer(
                "Usage: /question <your question>\n\n" "Sends your question directly to the LLM (no tool usage)."
            )
            return

        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        try:
            memory = self._get_or_create_memory(chat_id)
            session = self._get_user_session(message)
            self.logger.info("Chat %s: /question %s...", chat_id, question[:50])

            with telegram_chat_scope(chat_id):
                response, pending = await self._ask_with_auth_requirements(
                    lambda: self.agent.ask(
                        self._enrich_question(question, session),
                        user_id=session.user_id,
                        session_id=session.session_id,
                        memory=memory,
                        output_mode=OutputMode.TELEGRAM,
                        use_tools=False,
                    )
                )

            typing_task.cancel()
            parsed = self._parse_response(response)
            await self._send_parsed_response(message, parsed)
            await self._send_auth_prompts(message, session, pending)
        except Exception as e:
            typing_task.cancel()
            self.logger.error("Error in /question: %s", e, exc_info=True)
            await message.answer("❌ Sorry, I encountered an error. Please try again.")
        finally:
            typing_task.cancel()

    def _enabled_auth_methods(self) -> set:
        """Names of the auth methods this bot's strategy actually serves."""
        strategy = self._auth_strategy
        if strategy is None:
            return set()
        if isinstance(strategy, CompositeAuthStrategy):
            return set(strategy.strategies)
        return {strategy.name}

    def _setup_browser_mode(self) -> None:
        """Validate and wire browser-mode login at construction (FEAT-854).

        Raises:
            ValueError: browser mode is configured but cannot work.
        """
        if getattr(self.config, "auth_open_mode", "webview") != "browser" or self._auth_strategy is None:
            return
        name = getattr(self.config, "name", "?")
        if self.app is None:
            raise ValueError(
                f"Agent '{name}': auth_open_mode='browser' requires the shared aiohttp app "
                "(the completion endpoints and the bot must run in the same server)."
            )
        if not self._bot_id:
            raise ValueError(f"Agent '{name}': auth_open_mode='browser' could not resolve the bot id.")
        bot_id = str(self._bot_id)
        get_or_create_browser_login_registry(self.app)
        page_methods = sorted(self._enabled_auth_methods() & PAGE_AUTH_METHODS)
        missing = ensure_navigator_browser_verifiers(
            self.app, bot_id=bot_id, methods=page_methods, tenant_id=self.config.tenant
        )
        if missing:
            methods = ", ".join(missing)
            raise ValueError(
                f"Agent '{name}': browser mode requires identity verifiers for: {methods}. "
                f"Register a verifier under app['telegram_browser_identity_verifiers']['{bot_id}']"
                "[<method>] before startup, or configure AUTH_SECRET_KEY / OAUTH_JWT_KEYS "
                "shared with the Navigator issuer."
            )
        self.app.setdefault(TELEGRAM_WRAPPERS_APP_KEY, {})[bot_id] = self
        self.logger.info(
            "Browser-mode login enabled for bot %s (methods: %s)", bot_id, sorted(self._enabled_auth_methods())
        )

    async def _get_bot_username(self) -> Optional[str]:
        """Return the bot's @username (cached after the first success), or None."""
        cached = getattr(self, "_bot_username", None)
        if cached:
            return cached
        try:
            me = await self.bot.get_me()
        except Exception:  # noqa: BLE001 - deep link is optional
            self.logger.debug("get_me() failed; browser success page will omit the deep link", exc_info=True)
            return None
        self._bot_username = getattr(me, "username", None)
        return self._bot_username

    async def handle_login(self, message: Message) -> None:
        """Serialize browser authentication changes with confirmation publication."""
        if getattr(self.config, "auth_open_mode", "webview") == "browser":
            lock = self.__dict__.setdefault("_browser_login_lock", asyncio.Lock())
            async with lock:
                await self._handle_login(message)
        else:
            await self._handle_login(message)

    async def _handle_login(self, message: Message) -> None:
        """Handle /login — show login WebApp button via configured strategy."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        session = self._get_user_session(message)
        browser_mode = getattr(self.config, "auth_open_mode", "webview") == "browser"
        if browser_mode:
            registry = get_or_create_browser_login_registry(self.app)
            text = message.text if isinstance(message.text, str) else ""
            parts = text.split(maxsplit=1)
            if len(parts) == 2:
                sender = message.from_user
                pending = registry.confirm(
                    parts[1].strip(),
                    bot_id=str(self._bot_id or ""),
                    telegram_id=sender.id if sender is not None else 0,
                    chat_id=chat_id,
                )
                if pending is None or session.authenticated:
                    await message.answer("Invalid or expired login code. Start again with /login.", parse_mode=None)
                    return
                coordinator = getattr(self, "_login_coordinator", None)
                if coordinator is not None:
                    await coordinator.cancel(telegram_id=session.telegram_id)
                await self._finish_authentication(
                    pending.candidate,
                    chat_id=chat_id,
                    staged=pending.requires_post_auth,
                )
                return
            registry.cancel(bot_id=str(self._bot_id or ""), telegram_id=session.telegram_id)
        coordinator = getattr(self, "_login_coordinator", None)
        if coordinator is not None:
            await coordinator.cancel(telegram_id=session.telegram_id)
        if session.authenticated:
            await message.answer(
                f"✅ Already authenticated as *{session.display_name}* "
                f"(`{session.nav_user_id}`).\n\n"
                "Use /logout to sign out.",
                parse_mode="Markdown",
            )
            return

        if not self._auth_strategy:
            await message.answer("❌ Authentication is not configured for this bot.")
            return

        # Generate CSRF state and delegate keyboard to strategy.
        browser_mode = getattr(self.config, "auth_open_mode", "webview") == "browser"
        registry = None
        if browser_mode:
            state = new_browser_state()
            registry = get_or_create_browser_login_registry(self.app)
            registry.register(
                BrowserLoginEntry(
                    state=state,
                    telegram_id=session.telegram_id,
                    chat_id=chat_id,
                    bot_id=str(self._bot_id or ""),
                    bot_username=await self._get_bot_username(),
                    created_at=time.monotonic(),
                )
            )
        else:
            state = secrets.token_urlsafe(32)

        try:
            keyboard = await self._auth_strategy.build_login_keyboard(self.config, state)
        except ValueError as exc:
            if registry is not None:
                registry.consume(state)
            await message.answer(f"❌ Login configuration error: {exc}")
            return

        # Compose prompt text based on the active auth method(s).
        # Use auth_methods (FEAT-109 list) rather than the legacy singleton
        # so that composite deployments get an appropriate message.
        methods = getattr(self.config, "auth_methods", [])
        if len(methods) > 1:
            prompt_text = "🔐 *Sign In*\n\n" "Tap the button below and choose how you'd like to authenticate."
        elif "google" in methods:
            prompt_text = "🔐 *Google Sign-In*\n\n" "Tap the button below to sign in with your Google account."
        elif "azure" in methods:
            prompt_text = (
                "\U0001f510 *Azure SSO*\n\n" "Tap the button below to sign in with your organization's Azure account."
            )
        elif "oauth2" in methods:
            provider = getattr(self.config, "oauth2_provider", "oauth2") or "oauth2"
            provider = provider.capitalize()
            prompt_text = f"🔐 *{provider} Authentication*\n\n" f"Tap the button below to sign in with {provider}."
        else:
            prompt_text = (
                "🔐 *Navigator Authentication*\n\n" "Tap the button below to sign in with your Navigator credentials."
            )

        if browser_mode:
            prompt_text += (
                "\n\nThe link opens in your browser. After signing in, send the /login code shown there in this chat."
            )
        await message.answer(prompt_text, reply_markup=keyboard, parse_mode="Markdown")

    async def handle_logout(self, message: Message) -> None:
        """Serialize browser authentication changes with confirmation publication."""
        if getattr(self.config, "auth_open_mode", "webview") == "browser":
            lock = self.__dict__.setdefault("_browser_login_lock", asyncio.Lock())
            async with lock:
                await self._handle_logout(message)
        else:
            await self._handle_logout(message)

    async def _handle_logout(self, message: Message) -> None:
        """Handle /logout — clear authentication state."""
        chat_id = message.chat.id
        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        session = self._get_user_session(message)
        if getattr(self.config, "auth_open_mode", "webview") == "browser":
            get_or_create_browser_login_registry(self.app).cancel(
                bot_id=str(self._bot_id or ""),
                telegram_id=session.telegram_id,
            )
        coordinator = getattr(self, "_login_coordinator", None)
        if coordinator is not None:
            await coordinator.cancel(telegram_id=session.telegram_id)
        # A persisted link outlives the in-memory session (bot restart), so it must stay removable.
        owner = await principal_for_session(session, tenant_id=self.config.tenant)
        linked = session.authenticated or owner is not None
        if not linked:
            await message.answer("ℹ️ You are not currently authenticated.")
            return

        old_name = session.display_name if session.authenticated else None
        service = self._identity_service()
        if service is not None:
            try:
                expected_user = owner.user_id if owner is not None else str(session.nav_user_id or "") or None
                await service.unlink_channel_identity(
                    "telegram",
                    str(session.telegram_id),
                    expected_user_id=expected_user,
                )
            except Exception:  # noqa: BLE001 - fail closed: never report a logout the link survived
                self.logger.warning(
                    "Could not unlink telegram identity on logout",
                    exc_info=True,
                )
                await message.answer("Could not log you out right now. Please try /logout again.", parse_mode=None)
                return
        session.clear_auth()
        who = f" Was authenticated as {old_name}." if old_name else ""
        await message.answer(
            f"👋 Logged out.{who}\nYour Telegram ID will be used for identification.",
            parse_mode=None,
        )

    async def handle_web_app_data(self, message: Message) -> None:
        """Webview adapter that delegates primary authentication to the shared core."""
        if not message.web_app_data or not message.from_user:
            return
        if not self._auth_strategy:
            return
        try:
            data = json.loads(message.web_app_data.data)
        except (json.JSONDecodeError, TypeError):
            await message.answer("❌ Invalid login response data.")
            return
        session = self._get_user_session(message)
        self._user_sessions.setdefault(session.telegram_id, session)
        if getattr(self.config, "post_auth_actions", None) or self._is_combined_payload(data):
            await self._handle_combined_auth(message, data, session)
            return
        success = await self._complete_auth_payload(
            data,
            telegram_id=session.telegram_id,
            chat_id=message.chat.id,
            notify=False,
            run_post_success=False,
        )
        if success:
            session = self._user_sessions.get(session.telegram_id, session)
            await message.answer(
                f"✅ Authenticated as *{session.display_name}* "
                f"(`{session.nav_user_id}`).\n\n"
                "Your identity will be used for all interactions.",
                parse_mode="Markdown",
                reply_markup=ReplyKeyboardRemove(),
            )
            await self._persist_principal_link(session)
            await self._initialize_user_context(session, message=message)
        else:
            await message.answer("❌ Login failed. Please try again with /login.")

    async def _prepare_browser_login(self, data: Dict[str, Any], *, browser_entry: BrowserLoginEntry) -> str:
        """Verify into an unpublished candidate and return its browser-only confirmation code.

        Raises:
            BrowserVerificationError: The credential, method or current attempt is invalid.
            BrowserVerifierUnavailableError: No verifier can complete authentication.
        """
        if not self._auth_strategy or browser_entry.bot_id != str(self._bot_id or ""):
            raise BrowserVerificationError("Browser login selected an unavailable bot")
        session = self._user_sessions.get(browser_entry.telegram_id) or TelegramUserSession(
            telegram_id=browser_entry.telegram_id
        )
        candidate = self._new_login_candidate(session)
        method = self._resolve_browser_auth_method(data)
        if method in PAGE_AUTH_METHODS:
            await self._authenticate_browser_identity(data, method, candidate, browser_entry)
            ok = True
        else:
            ok = await self._auth_strategy.handle_callback(data, candidate)
        staged = bool(getattr(self.config, "post_auth_actions", None) or self._is_combined_payload(data))
        if (
            not ok
            or not candidate.authenticated
            or not candidate.nav_user_id
            or (staged and not candidate.nav_session_token)
        ):
            raise BrowserVerificationError("Browser login could not be verified")
        return get_or_create_browser_login_registry(self.app).stage(
            browser_entry,
            candidate,
            requires_post_auth=staged,
        )

    async def _complete_auth_payload(
        self,
        data: Dict[str, Any],
        *,
        telegram_id: int,
        chat_id: int,
        notify: bool = True,
        browser_entry: Optional[BrowserLoginEntry] = None,
        run_post_success: bool = True,
    ) -> bool:
        """Run primary authentication and its post-success pipeline.

        Browser entries are rejected here: they must use candidate verification
        followed by code redemption. Webview payloads retain their strategy callback path. When ``run_post_success`` is False the caller owns
        principal-link persistence and user-context initialization (the webview
        adapter replies first, preserving its pre-FEAT-854 ordering).

        Raises:
            BrowserVerificationError: The browser credential or identity is invalid.
            BrowserVerifierUnavailableError: No verifier can complete browser authentication.
        """
        if browser_entry is not None:
            raise BrowserVerificationError("Browser login requires Telegram code confirmation")
        if not self._auth_strategy:
            return False
        session = self._user_sessions.get(telegram_id) or TelegramUserSession(telegram_id=telegram_id)
        staged = bool(getattr(self.config, "post_auth_actions", None) or self._is_combined_payload(data))
        target = self._new_login_candidate(session) if staged else session
        try:
            ok = await self._auth_strategy.handle_callback(data, target)
        except (BrowserVerificationError, BrowserVerifierUnavailableError):
            if notify:
                await self._notify_login_failed(chat_id)
            raise
        if not ok or not target.authenticated or not target.nav_user_id:
            if notify:
                await self._notify_login_failed(chat_id)
            return False
        return await self._finish_authentication(
            target,
            chat_id=chat_id,
            staged=staged,
            notify=notify,
            run_post_success=run_post_success,
        )

    async def _finish_authentication(
        self,
        target: TelegramUserSession,
        *,
        chat_id: int,
        staged: bool,
        notify: bool = True,
        run_post_success: bool = True,
    ) -> bool:
        """Publish a confirmed candidate or start its required post-auth actions."""
        if staged:
            if not target.nav_session_token:
                if notify:
                    await self._notify_login_failed(chat_id)
                return False
            await self._begin_login_attempt(target, chat_id=chat_id, send=self._chat_sender(chat_id))
            return True
        self._user_sessions[target.telegram_id] = target
        if notify:
            await self.bot.send_message(
                chat_id=chat_id,
                text=f"✅ Authenticated as *{target.display_name}* (`{target.nav_user_id}`).\n\n"
                "Your identity will be used for all interactions.",
                parse_mode="Markdown",
            )
        if not run_post_success:
            return True
        await self._persist_principal_link(target)
        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        try:
            await self._initialize_user_context(target)
        finally:
            typing_task.cancel()
        return True

    def _new_login_candidate(self, session: TelegramUserSession) -> TelegramUserSession:
        """Return an unauthenticated candidate retaining Telegram identity fields."""
        return TelegramUserSession(
            telegram_id=session.telegram_id,
            telegram_username=session.telegram_username,
            telegram_first_name=session.telegram_first_name,
            telegram_last_name=session.telegram_last_name,
        )

    def _resolve_browser_auth_method(self, data: Dict[str, Any]) -> str:
        """Return the enabled method targeted by a browser payload.

        Raises:
            BrowserVerificationError: The payload selects no valid configured method.
        """
        supplied = data.get("auth_method")
        if isinstance(self._auth_strategy, CompositeAuthStrategy):
            if not isinstance(supplied, str) or supplied not in self._auth_strategy.strategies:
                raise BrowserVerificationError("Browser payload selected an unavailable authentication method")
            return supplied
        method = self._auth_strategy.name
        if supplied is None and method == "basic":
            return method
        if supplied != method:
            raise BrowserVerificationError("Browser payload selected an unavailable authentication method")
        return method

    async def _authenticate_browser_identity(
        self,
        data: Dict[str, Any],
        method: str,
        target: TelegramUserSession,
        browser_entry: BrowserLoginEntry,
    ) -> None:
        """Authenticate a target exclusively from a verifier-proven identity.

        Raises:
            BrowserVerificationError: Credential or supplied identity claims are invalid.
            BrowserVerifierUnavailableError: No verifier is configured for this bot and method.
        """
        token = data.get("token")
        if not isinstance(token, str) or not token:
            raise BrowserVerificationError("Browser payload did not include a credential")
        verifier = get_browser_identity_verifier(
            self.app,
            bot_id=browser_entry.bot_id,
            auth_method=method,
        )
        if verifier is None:
            raise BrowserVerifierUnavailableError("Browser identity verifier is unavailable")
        try:
            identity = await verifier.verify(
                token,
                auth_method=method,
                bot_id=browser_entry.bot_id,
                tenant_id=self.config.tenant,
            )
        except (BrowserVerificationError, BrowserVerifierUnavailableError):
            raise
        except Exception as exc:
            self.logger.warning("Browser identity verifier failed for method %s: %s", method, exc)
            raise BrowserVerifierUnavailableError("Browser identity verifier is unavailable") from exc
        for field in ("user_id", "display_name", "email"):
            supplied = data.get(field)
            verified = getattr(identity, field)
            if supplied and verified is not None and str(supplied) != str(verified):
                raise BrowserVerificationError("Browser payload identity does not match the verified identity")
        target.set_authenticated(
            nav_user_id=identity.user_id,
            session_token=token,
            display_name=identity.display_name,
            email=identity.email,
        )
        if isinstance(self._auth_strategy, CompositeAuthStrategy):
            target.metadata["auth_method"] = method

    def _chat_sender(self, chat_id: int) -> Callable[..., Awaitable[Any]]:
        """Return a sender bound to one Telegram chat without requiring a Message."""

        async def send(text: str, **kwargs: Any) -> Any:
            return await self.bot.send_message(chat_id=chat_id, text=text, **kwargs)

        return send

    async def _notify_login_failed(self, chat_id: int) -> None:
        """Tell the chat authentication failed without masking the original error."""
        try:
            await self.bot.send_message(
                chat_id=chat_id,
                text="❌ Login failed. Please try again with /login.",
                parse_mode=None,
            )
        except Exception:  # noqa: BLE001 - notification is best effort
            self.logger.warning("Could not send login-failure notice to chat %s", chat_id, exc_info=True)

    async def _handle_combined_auth(
        self,
        message: Message,
        data: Dict[str, Any],
        session: TelegramUserSession,
    ) -> None:
        """Validate primary auth into a candidate, then start secondary authorization."""
        basic_data = data.get("basic_auth") or {
            k: v for k, v in data.items() if k not in {action.provider for action in self.config.post_auth_actions}
        }
        candidate = TelegramUserSession(
            telegram_id=session.telegram_id,
            telegram_username=session.telegram_username,
            telegram_first_name=session.telegram_first_name,
            telegram_last_name=session.telegram_last_name,
        )
        basic_ok = await self._auth_strategy.handle_callback(basic_data, candidate)
        if not basic_ok:
            await message.answer("❌ Login failed. Please try again with /login.")
            return
        if not candidate.authenticated or not candidate.nav_user_id or not candidate.nav_session_token:
            await message.answer("❌ Login failed. Please try again with /login.")
            return
        await self._start_login_attempt(message, candidate)

    async def _start_login_attempt(self, message: Message, candidate: TelegramUserSession) -> None:
        """Webview adapter over ``_begin_login_attempt``."""
        await self._begin_login_attempt(candidate, chat_id=message.chat.id, send=message.answer)

    async def _begin_login_attempt(
        self,
        candidate: TelegramUserSession,
        *,
        chat_id: int,
        send: Callable[..., Awaitable[Any]],
    ) -> None:
        """Create a pending attempt and send secondary Connect buttons."""
        from parrot.auth.principal import Principal

        actions = list(getattr(self.config, "post_auth_actions", None) or [])
        principal = Principal(
            user_id=str(candidate.nav_user_id),
            tenant_id=self.config.tenant,
            channel="telegram",
            channel_user_id=str(candidate.telegram_id),
        )
        attempt = self._login_coordinator.create(
            telegram_id=candidate.telegram_id,
            chat_id=chat_id,
            bot_id=str(self._bot_id or ""),
            principal=principal,
            permission_context=self._connection_permission_context(candidate, principal),
            candidate=candidate,
            actions=actions,
            expires_at=time.monotonic() + 600,
        )
        for action in actions:
            provider = self._post_auth_registry.get(action.provider)
            if provider is None:
                await self._login_coordinator.on_provider_failed(
                    attempt.attempt_id, action.provider, "provider unavailable"
                )
                if attempt.cancelled:
                    return
                continue
            try:
                url = await provider.build_auth_url(
                    attempt,
                    self.config,
                    getattr(self.config, "public_base_url", ""),
                )
                if attempt.state_expires_in is not None:
                    self._login_coordinator.cap_expiry(attempt.attempt_id, attempt.state_expires_in)
            except Exception:  # noqa: BLE001 - required failures are reported through the coordinator
                self.logger.exception("Failed to start staged login provider '%s'", action.provider)
                await self._login_coordinator.on_provider_failed(
                    attempt.attempt_id, action.provider, "authorization could not be started"
                )
                if attempt.cancelled:
                    return
                continue
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text=f"Connect {action.provider}", url=url)]]
            )
            await send(
                f"Authorize {action.provider} to finish login.",
                reply_markup=keyboard,
                parse_mode=None,
            )

    async def _finalize_login_attempt(self, attempt: PendingLoginAttempt) -> None:
        """Persist the link, promote the candidate, and initialize user context once."""
        candidate = attempt.candidate
        if attempt.cancelled or candidate is None or not candidate.authenticated or not candidate.nav_user_id:
            return
        await self._persist_principal_link(candidate)
        if attempt.cancelled:
            return
        self._user_sessions[attempt.telegram_id] = candidate
        notifier = self.app.get("telegram_connection_notifier") if self.app is not None else None
        if notifier is not None:
            # Completions were not applied while the candidate was pending (e.g. the <jira> prompt block).
            await notifier.run_completed_hooks(
                attempt.telegram_id, list(attempt.events.values()), bot_id=str(self._bot_id or "") or None
            )
        await self._initialize_user_context(candidate)
        await self.bot.send_message(
            chat_id=attempt.chat_id,
            text=f"Authenticated as {candidate.display_name}. Connected: {', '.join(sorted(attempt.completed))}.",
            parse_mode=None,
        )

    async def _expire_login_attempt(self, attempt: PendingLoginAttempt) -> None:
        """Tell the user an abandoned staged login timed out (the candidate was already discarded)."""
        await self.bot.send_message(
            chat_id=attempt.chat_id,
            text="Your login timed out before it was completed. Please try /login again.",
            parse_mode=None,
        )

    async def _fail_login_attempt(self, attempt: PendingLoginAttempt, reason: str) -> None:
        """Discard the candidate and report required authorization failure."""
        del reason
        providers = ", ".join(sorted(attempt.failed))
        await self.bot.send_message(
            chat_id=attempt.chat_id,
            text=f"Login requires authorization for {providers}. Please try again with /login.",
            parse_mode=None,
        )

    async def _execute_agent_method(self, message: Message, method_name: str, args_text: str) -> None:
        """Execute an agent method and send the result."""
        chat_id = message.chat.id

        # Check if method exists
        if not hasattr(self.agent, method_name):
            await message.answer(f"❌ Method '{method_name}' not found on agent.")
            return

        method = getattr(self.agent, method_name)
        if not callable(method):
            await message.answer(f"❌ '{method_name}' is not callable.")
            return
        from parrot.integrations.core.queued import queued_spec_of

        spec = queued_spec_of(method)
        if spec is not None:
            await message.answer(f"Use /{spec.command} — it runs in the background.")
            return

        # Start typing indicator
        typing_task = asyncio.create_task(self._typing_indicator(chat_id))

        try:
            self.logger.info("Chat %s: Calling %s(%s)", chat_id, method_name, args_text)

            # Parse arguments (simple space-separated for now)
            args = args_text.split() if args_text else []

            # Call the method
            if asyncio.iscoroutinefunction(method):
                if args:
                    result = await method(*args)
                else:
                    result = await method()
            else:
                if args:
                    result = method(*args)
                else:
                    result = method()

            # Stop typing
            typing_task.cancel()

            # Format and send result using parsed response
            parsed = self._parse_response(result)
            # The method name goes in a code span, not in ``*bold*``: a name
            # like ``report_resolved_tickets`` is two italic markers to
            # Markdown v1, which swallows the underscores (see
            # :meth:`_parse_response`). The prefix is prepended verbatim, so
            # it has to be written in the mode it will be sent in.
            label = f"<code>{method_name}</code>" if self.config.use_html else f"`{method_name}`"
            await self._send_parsed_response(message, parsed, prefix=f"✅ {label} result:\n\n")

        except Exception as e:
            typing_task.cancel()
            self.logger.error("Error calling %s: %s", method_name, e, exc_info=True)
            await message.answer(f"❌ Error calling {method_name}: {str(e)[:200]}")
        finally:
            typing_task.cancel()

    async def _typing_indicator(self, chat_id: int) -> None:
        """Background task that sends typing indicator every 4 seconds."""
        try:
            while True:
                try:
                    await self.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.logger.warning("Typing indicator failed for chat %s: %s", chat_id, exc)
                await asyncio.sleep(4)
        except asyncio.CancelledError:
            pass

    async def handle_message(self, message: Message) -> None:
        """
        Process incoming text message and send agent response.

        Steps:
        1. Check authorization
        2. Get/create conversation memory for this chat
        3. Call agent.ask() with the message
        4. Send response back to Telegram
        """
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        user_text = message.text
        if not user_text:
            return

        # Start continuous typing indicator
        typing_task = asyncio.create_task(self._typing_indicator(chat_id))

        try:
            # Check for suspended session first
            suspended_state = await self._state_manager.get_suspended_session(
                integration_id="telegram",
                chat_id=str(chat_id),
                user_id=str(message.from_user.id) if message.from_user else "unknown",
            )

            # Get conversation memory and user session
            memory = self._get_or_create_memory(chat_id)
            session = self._get_user_session(message)

            if suspended_state:
                session_id = suspended_state.get("session_id")
                agent_name = suspended_state.get("agent_name")

                # We have a suspended session, override session ID
                self.logger.info(
                    f"Chat {chat_id}: Found suspended session {session_id} for agent {agent_name}. Resuming..."
                )
                session.session_id = session_id

                from parrot.core.orchestrator.autonomous import AutonomousOrchestrator

                # Create a lightweight orchestrator or use existing one if possible
                # We'll instantiate one just for this resume operation.
                # Ideally, this should use the central orchestrator, but typically methods are stateless enough.
                orchestrator = AutonomousOrchestrator(
                    bot_manager=getattr(self.bot, "manager", None),
                    agent_registry=getattr(self.agent, "registry", None),
                )

                # We pass the message text to resume_agent
                result = await orchestrator.resume_agent(
                    session_id=session_id, user_input=user_text, state=suspended_state
                )

                # Clear state if successful so we don't trap the user forever
                if result.success:
                    await self._state_manager.clear_suspended_state(
                        integration_id="telegram",
                        chat_id=str(chat_id),
                        user_id=str(message.from_user.id) if message.from_user else "unknown",
                    )

                parsed = self._parse_response(result.result)
                typing_task.cancel()
                await self._send_parsed_response(message, parsed)
                return

            # Call the agent
            self.logger.info(f"Chat {chat_id} (user {session.user_id}): " f"Processing message: {user_text[:50]}...")

            # FEAT-120: cache user message ID for reply context lookup
            self._cache_message_id(chat_id, message.message_id, user_text)

            # FEAT-120: prepend reply context before calling agent
            reply_ctx = self._extract_reply_context(message)
            if reply_ctx:
                user_text = reply_ctx + user_text

            with telegram_chat_scope(chat_id):
                response, pending = await self._invoke_agent(
                    session,
                    user_text,
                    memory=memory,
                    output_mode=OutputMode.TELEGRAM,
                    message=message,
                )

            # Parse and extract response content
            parsed = self._parse_response(response)

            # Stop typing indicator before sending response
            typing_task.cancel()

            # Send parsed response (handles text, images, documents, tables, code)
            sent = await self._send_parsed_response(message, parsed)
            await self._send_auth_prompts(message, session, pending)
            await self._send_suggestion_keyboard(message, session, response)

            # FEAT-120: cache bot message ID and persist metadata
            bot_msg_id = sent.message_id if sent else 0
            self._cache_message_id(chat_id, bot_msg_id, str(parsed)[:200])
            await self._store_telegram_metadata(
                memory,
                session.user_id,
                session.session_id,
                message.message_id,
                bot_msg_id,
            )

        except Exception as e:
            from parrot.core.exceptions import HumanInteractionInterrupt

            if isinstance(e, HumanInteractionInterrupt):
                # Agent requested human input — send prompt and suspend
                typing_task.cancel()
                prompt_text = str(e)
                self.logger.info(f"Chat {chat_id}: Agent requested handoff. Prompt: {prompt_text[:80]}...")
                await message.answer(prompt_text)
                user_id_str = str(message.from_user.id) if message.from_user else "unknown"
                await self._state_manager.set_suspended_state(
                    integration_id="telegram",
                    chat_id=str(chat_id),
                    user_id=user_id_str,
                    session_id=getattr(e, "session_id", session.session_id),
                    agent_name=getattr(self.agent, "name", "unknown"),
                )
            elif isinstance(e, asyncio.TimeoutError):
                self.logger.error(
                    "Chat %s: agent.ask exceeded %.0fs timeout — releasing lock",
                    chat_id,
                    self.config.agent_timeout,
                )
                typing_task.cancel()
                await message.answer(
                    "⏱️ Your request is taking too long. " "Please try again or simplify the question."
                )
            else:
                self.logger.error("Error processing message: %s", e, exc_info=True)
                await message.answer("❌ Sorry, I encountered an error processing your request. " "Please try again.")
        finally:
            # Ensure typing indicator is stopped
            typing_task.cancel()

    # ─── Group/Channel Message Handlers ──────────────────────────────────

    async def handle_group_ask(self, message: Message) -> None:
        """
        Handle /ask command in group chats.

        Usage:
            /ask what is Python?
            /ask@botname explain machine learning

        Strips the /ask command and processes the remaining query.
        """
        await self._process_group_query(message)

    async def handle_group_mention(self, message: Message) -> None:
        """
        Handle @mention in group chats.

        Usage:
            @botname what is AI?
            Hey @botname tell me about Python

        Responds when the bot is explicitly mentioned.
        """
        await self._process_group_query(message)

    async def handle_channel_mention(self, message: Message) -> None:
        """
        Handle @mention in channel posts.

        Note: Channel posts don't have a from_user by default.
        The bot must be an admin of the channel.
        """
        await self._process_group_query(message, is_channel=True)

    async def _process_group_query(self, message: Message, is_channel: bool = False) -> None:
        """
        Process a group/channel query and send the response.

        Args:
            message: The incoming Telegram message
            is_channel: True if this is a channel post (no from_user)
        """
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.reply("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        # Extract the actual query (strips @mention and /command)
        query = await extract_query_from_mention(message, self.bot)

        if not query:
            if is_channel:
                return  # Silent skip for empty channel mentions
            await message.reply("You mentioned me but didn't ask anything! " "Try: @me your question here")
            return

        # Start typing indicator
        typing_task = asyncio.create_task(self._typing_indicator(chat_id))

        try:
            # Check for suspended session first
            suspended_state = await self._state_manager.get_suspended_session(
                integration_id="telegram",
                chat_id=str(chat_id),
                user_id=str(message.from_user.id) if message.from_user else "unknown",
            )

            # Get conversation memory and user session
            memory = self._get_or_create_memory(chat_id)
            session = self._get_user_session(message)

            if suspended_state:
                session_id = suspended_state.get("session_id")
                agent_name = suspended_state.get("agent_name")

                # We have a suspended session, override session ID
                self.logger.info(
                    f"Chat {chat_id}: Found suspended session {session_id} for agent {agent_name}. Resuming..."
                )
                session.session_id = session_id

                from parrot.core.orchestrator.autonomous import AutonomousOrchestrator

                orchestrator = AutonomousOrchestrator(
                    bot_manager=getattr(self.bot, "manager", None),
                    agent_registry=getattr(self.agent, "registry", None),
                )

                result = await orchestrator.resume_agent(session_id=session_id, user_input=query, state=suspended_state)

                if result.success:
                    await self._state_manager.clear_suspended_state(
                        integration_id="telegram",
                        chat_id=str(chat_id),
                        user_id=str(message.from_user.id) if message.from_user else "unknown",
                    )

                parsed = self._parse_response(result.result)
                typing_task.cancel()
                await self._send_parsed_response(message, parsed)
                return

            self.logger.info(f"Chat {chat_id} (user {session.user_id}): " f"Processing group query: {query[:50]}...")

            # Call the agent
            with telegram_chat_scope(chat_id):
                response, pending = await self._invoke_agent(
                    session,
                    query,
                    memory=memory,
                    output_mode=OutputMode.TELEGRAM,
                    message=message,
                )

            # Parse response
            parsed = self._parse_response(response)

            # Stop typing before sending
            typing_task.cancel()

            # Send response (reply in thread if configured)
            await self._send_group_response(message, parsed)
            await self._send_auth_prompts(message, session, pending)

        except Exception as e:
            from parrot.core.exceptions import HumanInteractionInterrupt

            if isinstance(e, HumanInteractionInterrupt):
                typing_task.cancel()
                prompt_text = str(e)
                self.logger.info(f"Chat {chat_id}: Agent requested handoff in group. Prompt: {prompt_text[:80]}...")
                await message.reply(prompt_text)
                user_id_str = str(message.from_user.id) if message.from_user else "unknown"
                await self._state_manager.set_suspended_state(
                    integration_id="telegram",
                    chat_id=str(chat_id),
                    user_id=user_id_str,
                    session_id=getattr(e, "session_id", session.session_id),
                    agent_name=getattr(self.agent, "name", "unknown"),
                )
            else:
                typing_task.cancel()
                self.logger.error("Error processing group query: %s", e, exc_info=True)
                await message.reply("❌ Sorry, I encountered an error processing your request.")
        finally:
            typing_task.cancel()

    async def _send_group_response(self, message: Message, parsed: ParsedResponse) -> None:
        """
        Send response to a group message.

        Uses reply (thread) mode if configured, otherwise sends directly.
        """
        if self.config.reply_in_thread:
            # Reply to the original message (creates/continues thread)
            await self._send_parsed_response_reply(message, parsed)
        else:
            # Send as regular message
            await self._send_parsed_response(message, parsed)

    async def _send_parsed_response_reply(self, message: Message, parsed: ParsedResponse, prefix: str = "") -> None:
        """Send parsed response as a reply to the original message."""
        # Build the text response
        text_parts = []

        if prefix:
            text_parts.append(prefix)

        if parsed.text:
            text_to_add = parsed.text
            if self.config.use_html:
                # Convert Markdown to HTML
                text_to_add = self._markdown_to_html(text_to_add)
            else:
                # Convert Headers to Bold for Legacy Markdown
                text_to_add = self._convert_headers_to_bold(text_to_add)
            text_parts.append(text_to_add)

        # Add code block if present
        if parsed.has_code:
            lang = parsed.code_language or ""
            if self.config.use_html:
                code_block = f'<pre><code class="language-{lang}">\n{parsed.code}\n</code></pre>'
            else:
                code_block = f"```{lang}\n{parsed.code}\n```"
            text_parts.append(code_block)

        # Add table if present (as markdown)
        if parsed.has_table and parsed.table_markdown:
            if self.config.use_html:
                # Tables are tricky in Telegram HTML. Best to use <pre> block for alignment.
                text_parts.append(f"<pre>\n{parsed.table_markdown}\n</pre>")
            else:
                text_parts.append(f"```\n{parsed.table_markdown}\n```")

        # Send the text message as reply
        full_text = "\n\n".join(text_parts)

        parse_mode = "HTML" if self.config.use_html else "Markdown"

        if full_text.strip():
            await self._send_long_reply(message, full_text, parse_mode=parse_mode)

        # Send attachments (images, documents, media, charts)
        # These are sent as separate messages but still in reply context
        await self._send_attachments(message.chat.id, parsed)

    async def _send_long_reply(
        self,
        message: Message,
        text: str,
        max_length: int = 4096,
        parse_mode: str = "Markdown",
    ) -> None:
        """Send a long message as reply, splitting if necessary."""
        if not text:
            text = "..."

        # Split into chunks if needed
        if len(text) <= max_length:
            chunks = [text]
        else:
            chunks = []
            current = ""
            for line in text.split("\n"):
                if len(current) + len(line) + 1 > max_length:
                    if current:
                        chunks.append(current)
                    current = line
                else:
                    current += ("\n" if current else "") + line
            if current:
                chunks.append(current)

        # First chunk as reply, rest as regular messages
        for i, chunk in enumerate(chunks):
            if i == 0:
                await self._send_safe_reply(message, chunk, parse_mode=parse_mode)
            else:
                await self._send_safe_message(message, chunk, parse_mode=parse_mode)
            await asyncio.sleep(0.3)  # Rate limiting

    async def _send_safe_reply(self, message: Message, text: str, parse_mode: Optional[str] = None) -> None:
        """Send a reply with retry logic for markdown errors."""

        async def _reply(txt, mode):
            await message.reply(txt, parse_mode=mode)

        await self._try_send_message(_reply, text, parse_mode)

    async def _send_safe_message(
        self, message: Message, text: str, parse_mode: Optional[str] = None
    ) -> Optional[Message]:
        """Send a message with retry logic for markdown errors.

        Returns:
            The sent Message object, or None if sending failed.
        """
        sent: Optional[Message] = None

        async def _answer(txt, mode):
            nonlocal sent
            sent = await message.answer(txt, parse_mode=mode)

        await self._try_send_message(_answer, text, parse_mode)
        return sent

    async def _try_send_message(self, send_func: Callable, text: str, parse_mode: Optional[str] = None) -> None:
        """
        Attempt to send a message with error handling and plaintext fallback.

        On a Telegram 'can't parse entities' error the formatted text is
        stripped of all Markdown/HTML and re-sent as plain text.  LLM output
        frequently contains unbalanced `*`, `` ` `` or `_` characters that
        Telegram's legacy Markdown parser cannot recover from, so we do not
        attempt to re-send with the same parse_mode.
        """
        safe_text = (text or "...")[:4096]

        try:
            await send_func(safe_text, parse_mode)
            return

        except Exception as e:
            is_parse_error = "can't parse entities" in str(e) or "Bad Request" in str(e)

            if is_parse_error and parse_mode:
                # Strip all markup and deliver as plain text.
                plain = self._strip_markdown(safe_text)
                self.logger.info(
                    f"Telegram parse error (mode={parse_mode}), " f"falling back to plain text. Error: {e}"
                )
                try:
                    await send_func(plain, None)
                    return
                except Exception as fallback_e:
                    self.logger.error(
                        f"Plain-text fallback also failed: {fallback_e}",
                        exc_info=True,
                    )
            else:
                self.logger.warning("Failed to send message (mode=%s): %s", parse_mode, e)
                # Non-parse error: still try bare plaintext as last resort.
                try:
                    await send_func(safe_text, None)
                except Exception as fallback_e:
                    self.logger.error(
                        f"Final fallback failed: {fallback_e}",
                        exc_info=True,
                    )

    @staticmethod
    def _routing_kwargs(
        message_thread_id: Optional[int] = None,
        reply_to_message_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Build the Bot API destination kwargs for a topic/reply-routed send.

        Only the keys that are set are returned, so callers that pass no
        routing information issue exactly the same Bot API calls as before.

        Args:
            message_thread_id: Forum topic id to post into, if any.
            reply_to_message_id: Message id to reply to, if any.

        Returns:
            A dict with ``message_thread_id`` and/or ``reply_parameters``.
            ``allow_sending_without_reply=True`` keeps the send (and therefore
            the topic) working when the original message has been deleted.
        """
        kwargs: Dict[str, Any] = {}
        if message_thread_id is not None:
            kwargs["message_thread_id"] = message_thread_id
        if reply_to_message_id is not None:
            kwargs["reply_parameters"] = ReplyParameters(
                message_id=reply_to_message_id,
                allow_sending_without_reply=True,
            )
        return kwargs

    @staticmethod
    def _split_text_chunks(text: str, max_length: int = 4096) -> List[str]:
        """Split text into line-aligned chunks of at most ``max_length`` characters.

        Mirrors the splitting used by ``_send_long_message``; a single line
        longer than ``max_length`` is hard-split so no chunk exceeds the limit.

        Args:
            text: Text to split.
            max_length: Maximum chunk length.

        Returns:
            Ordered list of non-empty chunks.
        """
        if len(text) <= max_length:
            return [text]
        chunks: List[str] = []
        current = ""
        for line in text.split("\n"):
            while len(line) > max_length:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(line[:max_length])
                line = line[max_length:]
            if len(current) + len(line) + 1 > max_length:
                if current:
                    chunks.append(current)
                current = line
            else:
                current += ("\n" if current else "") + line
        if current:
            chunks.append(current)
        return chunks

    def _build_parsed_text(self, parsed: ParsedResponse, prefix: str = "") -> str:
        """Render the text portion (prefix, text, code, table) of a ParsedResponse.

        Args:
            parsed: Parsed agent response.
            prefix: Optional leading text.

        Returns:
            The formatted text in the configured parse mode (may be empty).
        """
        text_parts: List[str] = []
        if prefix:
            text_parts.append(prefix)
        if parsed.text:
            if self.config.use_html:
                text_parts.append(self._markdown_to_html(parsed.text))
            else:
                text_parts.append(self._convert_headers_to_bold(parsed.text))
        if parsed.has_code:
            lang = parsed.code_language or ""
            if self.config.use_html:
                text_parts.append(f'<pre><code class="language-{lang}">\n{parsed.code}\n</code></pre>')
            else:
                text_parts.append(f"```{lang}\n{parsed.code}\n```")
        if parsed.has_table and parsed.table_markdown:
            if self.config.use_html:
                text_parts.append(f"<pre>\n{parsed.table_markdown}\n</pre>")
            else:
                text_parts.append(f"```\n{parsed.table_markdown}\n```")
        return "\n\n".join(text_parts)

    async def _send_routed_text(
        self,
        chat_id: int,
        text: str,
        parse_mode: Optional[str],
        routing: Dict[str, Any],
    ) -> None:
        """Send one text message to a captured destination with plain-text fallback.

        Args:
            chat_id: Target chat.
            text: Text to send (truncated to 4096 by ``_try_send_message``).
            parse_mode: Telegram parse mode, or None for plain text.
            routing: Destination kwargs from ``_routing_kwargs``; reused on
                every retry so fallbacks stay in the same topic/reply.
        """

        async def _send(txt: str, mode: Optional[str]) -> None:
            await self.bot.send_message(chat_id=chat_id, text=txt, parse_mode=mode, **routing)

        await self._try_send_message(_send, text, parse_mode)

    async def send_parsed_to_chat(
        self,
        chat_id: int,
        parsed: ParsedResponse,
        *,
        message_thread_id: Optional[int] = None,
        reply_to_message_id: Optional[int] = None,
        prefix: str = "",
    ) -> None:
        """Deliver text and all attachments to a captured chat/topic/reply target.

        Used when no aiogram ``Message`` is available (e.g. a background job
        finishing after the command message was handled or deleted). Text is
        sent in <=4096-character chunks with the same Markdown -> plain-text
        fallback as ``_send_long_message``; every chunk, retry and attachment
        carries the same forum topic and ``ReplyParameters``.

        Args:
            chat_id: Target chat.
            parsed: Parsed agent response.
            message_thread_id: Forum topic id, if the command came from a topic.
            reply_to_message_id: Original command message id to reply to.
            prefix: Optional leading text.
        """
        routing = self._routing_kwargs(message_thread_id, reply_to_message_id)
        full_text = self._build_parsed_text(parsed, prefix)
        parse_mode = "HTML" if self.config.use_html else "Markdown"

        if full_text.strip():
            for chunk in self._split_text_chunks(full_text, 4096):
                await self._send_routed_text(chat_id, chunk, parse_mode, routing)
                await asyncio.sleep(0.3)  # Rate limiting

        await self._send_attachments(
            chat_id,
            parsed,
            message_thread_id=message_thread_id,
            reply_to_message_id=reply_to_message_id,
        )

        # Remote media URLs are delivered as text links (no send_video by URL).
        media_urls = list(getattr(parsed, "media_urls", []) or [])
        if media_urls:
            try:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text="\n".join(f"🎬 {url}" for url in media_urls),
                    **routing,
                )
            except Exception as e:  # noqa: BLE001 — a failed attachment must not abort the reply
                self.logger.error("Failed to send media URL links: %s", e)

    async def _send_url_photos(
        self,
        chat_id: int,
        urls: List[str],
        *,
        message_thread_id: Optional[int] = None,
        reply_to_message_id: Optional[int] = None,
    ) -> None:
        """Download each remote image URL (bounded, allowlisted) and send it as a photo.

        Args:
            chat_id: Target chat.
            urls: http(s) image URLs from ``ParsedResponse.image_urls``.
            message_thread_id: Optional forum topic to post into.
            reply_to_message_id: Optional message id to reply to.
        """
        routing = self._routing_kwargs(message_thread_id, reply_to_message_id)
        hosts = allowed_media_hosts()
        total = len(urls)
        for idx, url in enumerate(urls, start=1):
            try:
                async with temp_download(url, allowed_hosts=hosts) as path:
                    caption = f"Figure {idx}" if total > 1 else None
                    await self.bot.send_photo(chat_id=chat_id, photo=FSInputFile(path), caption=caption, **routing)
                await asyncio.sleep(0.3)
            except MediaDownloadRefused as exc:
                self.logger.warning("Refused image URL %s: %s", url, exc)
            except Exception as exc:  # noqa: BLE001 — a failed attachment must not abort the reply
                self.logger.error("Failed to send image URL %s: %s", url, exc)

    async def _send_attachments(
        self,
        chat_id: int,
        parsed: ParsedResponse,
        *,
        message_thread_id: Optional[int] = None,
        reply_to_message_id: Optional[int] = None,
    ) -> None:
        """Send attachments (images, documents, media, charts) to a chat.

        Args:
            chat_id: Target chat.
            parsed: Parsed agent response.
            message_thread_id: Optional forum topic to post into.
            reply_to_message_id: Optional message id to reply to; every send
                uses ``allow_sending_without_reply=True``.
        """
        routing = self._routing_kwargs(message_thread_id, reply_to_message_id)
        # Send charts
        if hasattr(parsed, "charts") and parsed.charts:
            for chart in parsed.charts:
                try:
                    image_path = chart.path

                    # SVG not supported by Telegram - convert to PNG
                    if chart.format.lower() == "svg" or image_path.suffix.lower() == ".svg":
                        self.logger.info(f"Converting SVG chart to PNG: {chart.path.name}")
                        image_path = await self._convert_svg_to_png(chart.path)

                    caption = f"📊 {chart.title}"
                    if chart.chart_type and chart.chart_type != "unknown":
                        caption += f" ({chart.chart_type.replace('_', ' ').title()})"

                    if image_path.exists():
                        await self.bot.send_photo(
                            chat_id=chat_id,
                            photo=FSInputFile(image_path),
                            caption=caption[:200],
                            **routing,
                        )
                        await asyncio.sleep(0.3)
                except Exception as e:
                    self.logger.error("Failed to send chart '%s': %s", chart.title, e)

        # Remote image URLs (FEAT-601 M12)
        await self._send_url_photos(
            chat_id,
            list(getattr(parsed, "image_urls", []) or []),
            message_thread_id=message_thread_id,
            reply_to_message_id=reply_to_message_id,
        )

        # Send images
        for image_path in parsed.images:
            try:
                await self.bot.send_photo(
                    chat_id=chat_id,
                    photo=FSInputFile(image_path),
                    caption=image_path.name[:200] if len(parsed.images) > 1 else None,
                    **routing,
                )
                await asyncio.sleep(0.3)
            except Exception as e:
                self.logger.error("Failed to send image %s: %s", image_path, e)

        # Send documents
        for doc_path in parsed.documents:
            try:
                await self.bot.send_document(
                    chat_id=chat_id,
                    document=FSInputFile(doc_path),
                    caption=doc_path.name[:200],
                    **routing,
                )
                await asyncio.sleep(0.3)
            except Exception as e:
                self.logger.error("Failed to send document %s: %s", doc_path, e)

        # Send media (videos, audio)
        for media_path in parsed.media:
            try:
                suffix = media_path.suffix.lower()
                if suffix in (".mp4", ".avi", ".mov", ".webm", ".mkv"):
                    await self.bot.send_video(
                        chat_id=chat_id,
                        video=FSInputFile(media_path),
                        caption=media_path.name[:200],
                        **routing,
                    )
                elif suffix in (".mp3", ".wav", ".ogg", ".m4a"):
                    await self.bot.send_audio(
                        chat_id=chat_id,
                        audio=FSInputFile(media_path),
                        caption=media_path.name[:200],
                        **routing,
                    )
                else:
                    await self.bot.send_document(chat_id=chat_id, document=FSInputFile(media_path), **routing)
                await asyncio.sleep(0.3)
            except Exception as e:
                self.logger.error("Failed to send media %s: %s", media_path, e)

    async def handle_photo(self, message: Message) -> None:
        """Handle photo messages.

        Downloads the image to a temp file and passes its path to the agent
        via the ``attachments`` kwarg so downstream tools (e.g. JiraToolkit)
        can reference the file.
        """
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        # Get the largest photo (last element is highest resolution)
        photo = message.photo[-1]
        caption = message.caption or "Describe this image"

        await self.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)

        try:
            # Download photo to a persistent temp file
            file = await self.bot.get_file(photo.file_id)
            tg_ext = Path(file.file_path).suffix if file.file_path else ".jpg"
            tmp = tempfile.NamedTemporaryFile(suffix=tg_ext, prefix="tg_photo_", delete=False)
            await self.bot.download_file(file.file_path, tmp)
            tmp.close()
            tmp_path = Path(tmp.name)

            attachment_paths = [str(tmp_path)]

            # Get conversation memory and user session
            memory = self._get_or_create_memory(chat_id)
            session = self._get_user_session(message)

            # FEAT-120: cache user message ID
            self._cache_message_id(chat_id, message.message_id, caption)

            # FEAT-120: prepend reply context to enriched caption
            reply_ctx = self._extract_reply_context(message)
            enriched_caption = f"{caption}\n\n[Attached image saved at: {tmp_path}]"
            if reply_ctx:
                enriched_caption = reply_ctx + enriched_caption

            # Call agent with image (if supported)
            pending: List["AuthRequiredPayload"] = []
            with telegram_chat_scope(chat_id):
                if hasattr(self.agent, "ask_with_image"):
                    response, pending = await self._ask_with_auth_requirements(
                        lambda: self.agent.ask_with_image(
                            self._enrich_question(enriched_caption, session),
                            image_path=tmp_path,
                            user_id=session.user_id,
                            session_id=session.session_id,
                            memory=memory,
                            attachments=attachment_paths,
                        )
                    )
                else:
                    response, pending = await self._invoke_agent(
                        session,
                        enriched_caption,
                        memory=memory,
                        output_mode=OutputMode.TELEGRAM,
                        message=message,
                        attachments=attachment_paths,
                    )

            parsed = self._parse_response(response)
            sent = await self._send_parsed_response(message, parsed)
            await self._send_auth_prompts(message, session, pending)

            # FEAT-120: cache bot message ID and store metadata
            bot_msg_id = sent.message_id if sent else 0
            self._cache_message_id(chat_id, bot_msg_id, str(parsed)[:200])
            await self._store_telegram_metadata(
                memory,
                session.user_id,
                session.session_id,
                message.message_id,
                bot_msg_id,
            )

            # NOTE: temp file is NOT deleted here.
            # Agent or downstream tools may still need the path.
            # Cleanup happens via OS temp directory rotation.

        except Exception as e:
            self.logger.error("Error processing photo: %s", e, exc_info=True)
            await message.answer("❌ Sorry, I couldn't process that image.")

    async def handle_document(self, message: Message) -> None:
        """Handle document messages — download and pass to agent.

        Downloads the document to a temp file and passes its path to the agent
        via the ``attachments`` kwarg (same pattern as ``handle_photo``).

        Steps:
            1. Auth check
            2. File size validation (against ``config.max_document_size_mb``)
            3. Download to temp file, preserving original extension
            4. Prepend reply context (FEAT-120)
            5. Call ``_invoke_agent`` with ``attachments=[path]``
            6. Cache message IDs and store metadata (FEAT-120)
        """
        chat_id = message.chat.id

        if not self._is_authorized(chat_id):
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            return

        document = message.document
        caption = message.caption or f"Process this document: {document.file_name or 'unnamed'}"

        # Size validation — skip when file_size is None (unknown, attempt download)
        max_bytes = self.config.max_document_size_mb * 1024 * 1024
        if document.file_size is not None and document.file_size > max_bytes:
            await message.answer(
                f"📄 Document too large "
                f"({document.file_size / (1024 * 1024):.1f} MB). "
                f"Maximum is {self.config.max_document_size_mb} MB."
            )
            return

        typing_task = asyncio.create_task(self._typing_indicator(chat_id))

        try:
            # Download document to a persistent temp file
            file = await self.bot.get_file(document.file_id)

            # Determine extension from original filename (more reliable than CDN path)
            if document.file_name:
                ext = Path(document.file_name).suffix or ".bin"
            else:
                ext = ".bin"

            tmp = tempfile.NamedTemporaryFile(suffix=ext, prefix="tg_doc_", delete=False)
            await self.bot.download_file(file.file_path, tmp)
            tmp.close()
            tmp_path = Path(tmp.name)

            self.logger.debug("Chat %d: Document downloaded to %s", chat_id, tmp_path)

            attachment_paths = [str(tmp_path)]

            # Get conversation memory and user session
            memory = self._get_or_create_memory(chat_id)
            session = self._get_user_session(message)

            # FEAT-120: cache user message ID
            self._cache_message_id(chat_id, message.message_id, caption[:200])

            # Enrich caption with file path
            enriched_caption = f"{caption}\n\n[Attached document saved at: {tmp_path}]"

            # FEAT-120: prepend reply context
            reply_ctx = self._extract_reply_context(message)
            if reply_ctx:
                enriched_caption = reply_ctx + enriched_caption

            with telegram_chat_scope(chat_id):
                response, pending = await self._invoke_agent(
                    session,
                    enriched_caption,
                    memory=memory,
                    output_mode=OutputMode.TELEGRAM,
                    message=message,
                    attachments=attachment_paths,
                )

            parsed = self._parse_response(response)
            typing_task.cancel()
            sent = await self._send_parsed_response(message, parsed)
            await self._send_auth_prompts(message, session, pending)

            # FEAT-120: cache bot message ID and store metadata
            bot_msg_id = sent.message_id if sent else 0
            self._cache_message_id(chat_id, bot_msg_id, str(parsed)[:200])
            await self._store_telegram_metadata(
                memory,
                session.user_id,
                session.session_id,
                message.message_id,
                bot_msg_id,
            )

            # NOTE: temp file is NOT deleted here (consistent with photo handler).
            # Agent or downstream tools may still need the path.

        except Exception as e:
            self.logger.error("Error processing document: %s", e, exc_info=True)
            await message.answer("❌ Sorry, I couldn't process that document.")
        finally:
            typing_task.cancel()

    # ─── Voice Note / Audio File Handler ─────────────────────────────────

    def _get_transcriber(self) -> "VoiceTranscriber":
        """Get or lazily create the VoiceTranscriber instance."""
        if self._transcriber is None:
            from ...voice.transcriber import VoiceTranscriber

            self._transcriber = VoiceTranscriber(self.config.voice_config)
        return self._transcriber

    async def _get_synthesizer(self) -> "VoiceSynthesizer":
        """Get or lazily create the VoiceSynthesizer instance (FEAT-213).

        Uses double-checked locking with ``_synthesizer_lock`` so that
        concurrent voice messages cannot both pass the ``None`` check and
        create duplicate synthesizer instances.

        Returns:
            The shared ``VoiceSynthesizer`` for this wrapper instance.
        """
        if self._synthesizer is None:
            async with self._synthesizer_lock:
                if self._synthesizer is None:  # double-checked locking
                    from ...voice.tts.synthesizer import VoiceSynthesizer
                    from ...voice.tts.models import TTSConfig

                    self._synthesizer = VoiceSynthesizer(
                        TTSConfig(
                            backend=self.config.tts_backend,
                            voice=self.config.tts_voice,
                            language=getattr(self.config, "tts_language", None),
                        )
                    )
        return self._synthesizer

    async def close(self) -> None:
        """Release resources held by the wrapper (call on shutdown)."""
        # Queued jobs first, and every step isolated: one failing close must not skip the rest.
        if getattr(self, "_queued_commands", None) is not None:
            try:
                await self._queued_commands.shutdown()
            except Exception:  # noqa: BLE001
                self.logger.warning("Queued-command shutdown failed", exc_info=True)
        if self._bot_id:
            try:
                from parrot.tools.reminder import unregister_telegram_bot

                unregister_telegram_bot(self._bot_id)
            except Exception:  # noqa: BLE001 - reminders are optional
                pass
        if self._transcriber is not None:
            try:
                await self._transcriber.close()
            except Exception:  # noqa: BLE001
                self.logger.warning("Transcriber close failed", exc_info=True)
            self._transcriber = None
        # FEAT-213: also close the TTS synthesizer if it was created
        if self._synthesizer is not None:
            try:
                await self._synthesizer.close()
            except Exception:  # noqa: BLE001
                self.logger.warning("Synthesizer close failed", exc_info=True)
            self._synthesizer = None
        # FEAT-647: cancel running knowledge-upload jobs (their finally deletes staged files)
        if getattr(self, "_knowledge_upload", None) is not None:
            try:
                await self._knowledge_upload.shutdown()
            except Exception:  # noqa: BLE001
                self.logger.warning("Knowledge-upload shutdown failed", exc_info=True)

    async def handle_voice(self, message: Message) -> None:
        """Handle voice note (ContentType.VOICE) and audio file (ContentType.AUDIO).

        Steps:
            1. Auth + voice-enabled check
            2. Duration pre-check (before download)
            3. Download to temp file via bot.get_file / bot.download_file
            4. Transcribe via VoiceTranscriber
            5. Optionally reply with italic transcription text
            6. Process transcribed text through the agent message flow
            7. Delete temp file in finally block
        """
        chat_id = message.chat.id
        content_type = "voice" if message.voice else "audio" if message.audio else "unknown"
        self.logger.info(
            "Chat %d: Received %s message (handle_voice entered)",
            chat_id,
            content_type,
        )

        if not self._is_authorized(chat_id):
            self.logger.warning("Chat %d: Voice message rejected — not authorized", chat_id)
            await message.answer("⛔ You are not authorized to use this bot.")
            return

        if not await self._check_authentication(message):
            self.logger.info(
                "Chat %d: Voice message skipped — authentication check failed",
                chat_id,
            )
            return

        # Skip if voice is not configured
        if not self.config.voice_enabled:
            self.logger.info(
                "Chat %d: Voice message ignored — voice_config not enabled " "(voice_config=%s)",
                chat_id,
                self.config.voice_config,
            )
            return

        voice_config = self.config.voice_config

        # Extract file_id, duration, and preferred suffix from message type
        if message.voice:
            file_id = message.voice.file_id
            duration = message.voice.duration or 0
            suffix = ".ogg"  # Telegram voice notes are always OGG/Opus
            self.logger.debug(
                "Chat %d: Voice note — file_id=%s, duration=%ds",
                chat_id,
                file_id,
                duration,
            )
        elif message.audio:
            file_id = message.audio.file_id
            duration = message.audio.duration or 0
            # Determine suffix from MIME type
            mt = (message.audio.mime_type or "").lower()
            if "ogg" in mt:
                suffix = ".ogg"
            elif "wav" in mt:
                suffix = ".wav"
            elif "m4a" in mt or "mp4" in mt:
                suffix = ".m4a"
            else:
                suffix = ".mp3"
            self.logger.debug(
                "Chat %d: Audio file — file_id=%s, duration=%ds, mime=%s",
                chat_id,
                file_id,
                duration,
                message.audio.mime_type,
            )
        else:
            self.logger.warning(
                "Chat %d: handle_voice called but message has no voice/audio",
                chat_id,
            )
            return

        # Duration pre-check (avoids large downloads for over-limit audio)
        if duration > voice_config.max_audio_duration_seconds:
            await message.answer(
                f"⏱ Audio too long ({duration}s). " f"Maximum is {voice_config.max_audio_duration_seconds}s."
            )
            return

        self.logger.info(
            "Chat %d: Starting voice processing — duration=%ds, suffix=%s",
            chat_id,
            duration,
            suffix,
        )
        typing_task = asyncio.create_task(self._typing_indicator(chat_id))
        tmp_path: Optional[Path] = None

        try:
            # Download audio from Telegram CDN to a temp file
            self.logger.debug("Chat %d: Calling bot.get_file(%s)", chat_id, file_id)
            file = await self.bot.get_file(file_id)
            self.logger.debug("Chat %d: Got file — file_path=%s", chat_id, file.file_path)
            if file.file_path:
                # Use the actual extension from the Telegram file path when available
                tg_ext = Path(file.file_path).suffix
                if tg_ext:
                    suffix = tg_ext

            tmp = tempfile.NamedTemporaryFile(suffix=suffix, prefix="tg_voice_", delete=False)
            await self.bot.download_file(file.file_path, tmp)
            tmp.close()
            tmp_path = Path(tmp.name)
            self.logger.info(
                "Chat %d: Downloaded voice to %s (%d bytes)",
                chat_id,
                tmp_path,
                tmp_path.stat().st_size,
            )

            # Transcribe
            self.logger.debug(
                "Chat %d: Starting transcription (backend=%s, language=%s)",
                chat_id,
                voice_config.backend.value,
                voice_config.language,
            )
            transcriber = self._get_transcriber()
            result = await transcriber.transcribe_file(tmp_path, language=voice_config.language)
            self.logger.info(
                "Chat %d: Transcription complete — text='%s' (lang=%s, %.1fs, %dms)",
                chat_id,
                result.text[:80],
                result.language,
                result.duration_seconds,
                result.processing_time_ms,
            )

            typing_task.cancel()

            if not result.text.strip():
                await message.answer(
                    "❓ Sorry, I couldn't understand the audio. " "Please try again or send a text message."
                )
                return

            # Optionally show transcription to user before processing
            if voice_config.show_transcription:
                await message.answer(f"🎙 _{result.text}_", parse_mode="Markdown")

            # Process transcribed text through the normal agent flow
            memory = self._get_or_create_memory(chat_id)
            session = self._get_user_session(message)

            self.logger.info(
                "Chat %d (user %s): Voice transcription [%s]: %s...",
                chat_id,
                session.user_id,
                result.language or "auto",
                result.text[:60],
            )

            # FEAT-120: cache user message ID and prepend reply context
            transcribed_text = result.text
            self._cache_message_id(chat_id, message.message_id, transcribed_text)
            reply_ctx = self._extract_reply_context(message)
            if reply_ctx:
                transcribed_text = reply_ctx + transcribed_text

            with telegram_chat_scope(chat_id):
                response, pending = await self._invoke_agent(
                    session,
                    transcribed_text,
                    memory=memory,
                    output_mode=OutputMode.TELEGRAM,
                    message=message,
                )

            parsed = self._parse_response(response)
            sent = await self._send_parsed_response(message, parsed)
            await self._send_auth_prompts(message, session, pending)

            # FEAT-213: TTS voice reply — synthesize and send as voice note
            # when the input was a voice message and TTS is enabled.
            if self.config.tts_enabled and self.config.reply_in_kind and parsed.text and parsed.text.strip():
                try:
                    from aiogram.types import BufferedInputFile

                    # FIX-3: Strip Markdown before feeding text to TTS so
                    # the engine does not speak formatting tokens aloud
                    # (e.g. "asterisk asterisk hello asterisk asterisk").
                    tts_text = self._strip_markdown(parsed.text).strip()
                    if not tts_text:
                        self.logger.debug(
                            "Chat %d: TTS skipped — text empty after markdown strip",
                            chat_id,
                        )
                    else:
                        # FIX-2: Show RECORD_VOICE indicator while synthesizing.
                        await self.bot.send_chat_action(chat_id=chat_id, action=ChatAction.RECORD_VOICE)

                        synth = await self._get_synthesizer()
                        # FIX-4: forward language from config
                        tts_language = getattr(self.config, "tts_language", None)
                        tts_result = await synth.synthesize(
                            tts_text,
                            language=tts_language,
                        )

                        ogg_bytes = await asyncio.to_thread(
                            self._tts_audio_to_ogg,
                            tts_result.audio,
                            tts_result.mime_format,
                        )

                        await self.bot.send_voice(
                            chat_id,
                            BufferedInputFile(ogg_bytes, filename="reply.ogg"),
                        )
                        self.logger.info(
                            "Chat %d: Sent voice reply (%d bytes OGG/Opus, " "source mime=%s)",
                            chat_id,
                            len(ogg_bytes),
                            tts_result.mime_format,
                        )
                except Exception as exc:  # noqa: BLE001 — never break the message flow
                    self.logger.warning(
                        "Chat %d: Voice reply failed (text-only fallback): %s",
                        chat_id,
                        exc,
                    )

            # FEAT-120: cache bot message ID and store metadata
            bot_msg_id = sent.message_id if sent else 0
            self._cache_message_id(chat_id, bot_msg_id, str(parsed)[:200])
            await self._store_telegram_metadata(
                memory,
                session.user_id,
                session.session_id,
                message.message_id,
                bot_msg_id,
            )

        except ValueError as exc:
            # Duration limit or config validation error from transcriber
            typing_task.cancel()
            self.logger.warning("Voice validation error for chat %d: %s", chat_id, exc)
            await message.answer(f"⚠️ {exc}")
        except Exception as exc:
            typing_task.cancel()
            self.logger.error(
                "Error processing voice message for chat %d: %s",
                chat_id,
                exc,
                exc_info=True,
            )
            await message.answer("❌ Sorry, I couldn't process that voice message. Please try again.")
        finally:
            typing_task.cancel()
            # Always clean up the temp file
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError as exc:
                    self.logger.debug("Could not delete temp file %s: %s", tmp_path, exc)

    def _parse_response(self, response: Any) -> ParsedResponse:
        """Parse agent response into structured content.

        A raw ``dict``/``list``/``tuple`` result — what ``/call`` and the
        agent's report methods return — is rendered as a **code block**
        rather than as prose. Telegram's legacy Markdown parser reads the
        ``_`` in a key like ``window_hours`` as an italic marker: an odd
        number of them makes the API reject the whole message
        ("Bad Request: can't parse entities: Can't find end of the entity
        starting at byte offset N") and an even number silently eats the
        underscores, so ``ticket_count`` arrives as ``ticketcount``. A code
        block is inert in both parse modes and keeps the payload readable.

        ``default=str`` so a payload holding a ``datetime`` (or any other
        non-JSON value) still renders instead of raising.
        """
        parsed = parse_response(response)
        if isinstance(response, (dict, list, tuple)) and not parsed.has_code:
            try:
                parsed.code = json.dumps(response, indent=2, ensure_ascii=False, default=str)
            except (TypeError, ValueError):  # pragma: no cover — defensive
                parsed.code = repr(response)
            parsed.code_language = "json"
            parsed.text = ""
        return parsed

    def _extract_response_text(self, response: Any) -> str:
        """Extract text content from agent response (backward compatibility)."""
        parsed = self._parse_response(response)
        return parsed.text

    async def _convert_svg_to_png(self, svg_path: Path) -> Path:
        """
        Convert SVG to PNG for Telegram compatibility.

        Telegram Bot API does not support SVG images, so we must convert
        to a rasterized format.

        Args:
            svg_path: Path to the SVG file

        Returns:
            Path to the converted PNG file

        Note:
            Requires one of: cairosvg, svglib+reportlab, or wand
        """
        png_path = svg_path.with_suffix(".png")

        # If PNG already exists (cached), use it
        if png_path.exists():
            return png_path

        # Try conversion backends
        loop = asyncio.get_event_loop()

        def _do_convert():
            # Backend 1: cairosvg (best quality)
            try:
                import cairosvg

                cairosvg.svg2png(
                    url=str(svg_path),
                    write_to=str(png_path),
                    dpi=150,
                    output_width=1200,  # Good resolution for mobile
                )
                return png_path
            except ImportError:
                pass
            except Exception as e:
                self.logger.warning("cairosvg failed: %s", e)

            # Backend 2: svglib + reportlab
            try:
                from svglib.svglib import svg2rlg
                from reportlab.graphics import renderPM

                drawing = svg2rlg(str(svg_path))
                if drawing:
                    # Scale for good resolution
                    scale = 2.0
                    drawing.width *= scale
                    drawing.height *= scale
                    drawing.scale(scale, scale)

                    renderPM.drawToFile(drawing, str(png_path), fmt="PNG", dpi=150)
                    return png_path
            except ImportError:
                pass
            except Exception as e:
                self.logger.warning("svglib failed: %s", e)

            # Backend 3: wand (ImageMagick)
            try:
                from wand.image import Image as WandImage

                with WandImage(filename=str(svg_path), resolution=150) as img:
                    img.format = "png"
                    img.save(filename=str(png_path))
                return png_path
            except ImportError:
                pass
            except Exception as e:
                self.logger.warning("wand failed: %s", e)

            raise ImportError(
                "No SVG conversion backend available. " "Install one of: cairosvg, svglib, or wand (imagemagick)"
            )

        try:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as executor:
                return await loop.run_in_executor(executor, _do_convert)
        except ImportError as e:
            self.logger.error("SVG conversion failed: %s", e)
            raise

    async def _send_parsed_response(
        self, message: Message, parsed: ParsedResponse, prefix: str = ""
    ) -> Optional[Message]:
        """
        Send parsed response content to Telegram.

        Handles text, images, documents, code blocks, and tables.

        Returns:
            The first sent Message object (for message ID tracking), or None
            if nothing was sent or sending failed.
        """
        chat_id = message.chat.id
        first_sent: Optional[Message] = None

        # Build the text response
        text_parts = []

        if prefix:
            text_parts.append(prefix)

        if parsed.text:
            text_to_add = parsed.text
            if self.config.use_html:
                # Convert Markdown to HTML
                text_to_add = self._markdown_to_html(text_to_add)
            else:
                # Convert Headers to Bold for Legacy Markdown
                text_to_add = self._convert_headers_to_bold(text_to_add)
            text_parts.append(text_to_add)

        # Add code block if present
        if parsed.has_code:
            lang = parsed.code_language or ""
            if self.config.use_html:
                code_block = f'<pre><code class="language-{lang}">\n{parsed.code}\n</code></pre>'
            else:
                code_block = f"```{lang}\n{parsed.code}\n```"
            text_parts.append(code_block)

        # Add table if present (as markdown)
        if parsed.has_table and parsed.table_markdown:
            if self.config.use_html:
                # Tables are tricky in Telegram HTML. Best to use <pre> block for alignment.
                text_parts.append(f"<pre>\n{parsed.table_markdown}\n</pre>")
            else:
                text_parts.append(f"```\n{parsed.table_markdown}\n```")

        # Send the text message
        full_text = "\n\n".join(text_parts)

        parse_mode = "HTML" if self.config.use_html else "Markdown"

        if full_text.strip():
            first_sent = await self._send_long_message(message, full_text, parse_mode=parse_mode)

        # Send charts
        if hasattr(parsed, "charts") and parsed.charts:
            for chart in parsed.charts:
                try:
                    image_path = chart.path

                    # SVG not supported by Telegram - convert to PNG
                    if chart.format.lower() == "svg" or image_path.suffix.lower() == ".svg":
                        self.logger.info(f"Converting SVG chart to PNG: {chart.path.name}")
                        image_path = await self._convert_svg_to_png(chart.path)

                    # Send chart with title as caption
                    caption = f"📊 {chart.title}"
                    if chart.chart_type and chart.chart_type != "unknown":
                        caption += f" ({chart.chart_type.replace('_', ' ').title()})"

                    if image_path.exists():
                        await self.bot.send_photo(
                            chat_id=chat_id,
                            photo=FSInputFile(image_path),
                            caption=caption[:200],  # Telegram caption limit
                        )
                        await asyncio.sleep(0.3)  # Rate limiting

                        self.logger.info("Sent chart to Telegram: %s", chart.title)
                except Exception as e:
                    self.logger.error("Failed to send chart '%s': %s", chart.title, e)
                    # Send error message instead
                    await message.answer(f"⚠️ Could not display chart: {chart.title}")

        # Remote image URLs (FEAT-601 M12)
        await self._send_url_photos(chat_id, list(getattr(parsed, "image_urls", []) or []))

        # Remote media URLs (FEAT-601 M12) — send_video is out of scope; deliver as text links instead
        media_urls = list(getattr(parsed, "media_urls", []) or [])
        if media_urls:
            try:
                await message.answer("\n".join(f"🎬 {url}" for url in media_urls))
            except Exception as e:  # noqa: BLE001 — a failed attachment must not abort the reply
                self.logger.error("Failed to send media URL links: %s", e)

        # Send images as photos
        for image_path in parsed.images:
            try:
                await self.bot.send_photo(
                    chat_id=chat_id,
                    photo=FSInputFile(image_path),
                    caption=image_path.name[:200] if len(parsed.images) > 1 else None,
                )
                await asyncio.sleep(0.3)  # Rate limiting
            except Exception as e:
                self.logger.error("Failed to send image %s: %s", image_path, e)

        # Send documents
        for doc_path in parsed.documents:
            try:
                await self.bot.send_document(
                    chat_id=chat_id,
                    document=FSInputFile(doc_path),
                    caption=doc_path.name[:200],
                )
                await asyncio.sleep(0.3)  # Rate limiting
            except Exception as e:
                self.logger.error("Failed to send document %s: %s", doc_path, e)

        # Send media (videos, audio)
        for media_path in parsed.media:
            try:
                suffix = media_path.suffix.lower()
                if suffix in (".mp4", ".avi", ".mov", ".webm", ".mkv"):
                    await self.bot.send_video(
                        chat_id=chat_id,
                        video=FSInputFile(media_path),
                        caption=media_path.name[:200],
                    )
                elif suffix in (".mp3", ".wav", ".ogg", ".m4a"):
                    await self.bot.send_audio(
                        chat_id=chat_id,
                        audio=FSInputFile(media_path),
                        caption=media_path.name[:200],
                    )
                else:
                    await self.bot.send_document(chat_id=chat_id, document=FSInputFile(media_path))
                await asyncio.sleep(0.3)  # Rate limiting
            except Exception as e:
                self.logger.error("Failed to send media %s: %s", media_path, e)

        return first_sent

    async def _send_long_message(
        self,
        message: Message,
        text: str,
        max_length: int = 4096,
        parse_mode: str = "Markdown",
    ) -> Optional[Message]:
        """Send a long message, splitting if necessary.

        Returns:
            The first sent Message object, or None if nothing was sent.
        """
        if not text:
            text = "..."

        # Split into chunks if needed
        if len(text) <= max_length:
            chunks = [text]
        else:
            chunks = []
            current = ""
            for line in text.split("\n"):
                if len(current) + len(line) + 1 > max_length:
                    if current:
                        chunks.append(current)
                    current = line
                else:
                    current += ("\n" if current else "") + line
            if current:
                chunks.append(current)

        first_sent: Optional[Message] = None
        for chunk in chunks:
            sent = await self._send_safe_message(message, chunk, parse_mode=parse_mode)
            if first_sent is None:
                first_sent = sent
            await asyncio.sleep(0.3)  # Rate limiting
        return first_sent

    async def _send_response_files(self, message: Message, response: Any) -> None:
        """Send any file attachments from the agent response."""
        if not hasattr(response, "files"):
            return

        files = response.files or []
        for file_path in files:
            path = Path(file_path)
            if not await asyncio.to_thread(path.exists):
                continue

            # Determine file type and send appropriately
            suffix = path.suffix.lower()
            if suffix in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
                await message.answer_photo(FSInputFile(path))
            else:
                await message.answer_document(FSInputFile(path))

    def _markdown_to_html(self, text: str) -> str:
        """
        Convert Markdown text to Telegram-supported HTML.

        Telegram HTML support:
        <b>bold</b>, <strong>bold</strong>
        <i>italic</i>, <em>italic</em>
        <u>underline</u>, <ins>underline</ins>
        <s>strikethrough</s>, <strike>strikethrough</strike>, <del>strikethrough</del>
        <span class="tg-spoiler">spoiler</span>
        <a href="http://www.example.com/">inline URL</a>
        <code>inline fixed-width code</code>
        <pre>pre-formatted fixed-width code block</pre>
        """
        if not text:
            return ""

        try:
            # Convert markdown to HTML with basic extras
            html = markdown2.markdown(text, extras=["strike", "tables", "fenced-code-blocks", "code-friendly"])

            # Clean up HTML for Telegram

            # 1. Remove <p> tags (replace with double newline)
            html = html.replace("<p>", "").replace("</p>", "\n\n")

            # 2. Replace headers <h1>-<h6> with <b> (bold) + newline
            html = re.sub(r"<h[1-6]>(.*?)</h[1-6]>", r"<b>\1</b>\n", html)

            # 3. Handle lists <ul><li> -> • ...
            # Remove <ul> / </ul> wrapper
            html = html.replace("<ul>", "").replace("</ul>", "")
            # Replace <li> with bullet point
            html = html.replace("<li>", "• ").replace("</li>", "\n")

            # 3b. Handle ordered lists <ol><li> -> "1. ..." lines
            # Remove <ol> wrapper
            html = html.replace("<ol>", "").replace("</ol>", "")

            # Replace </li> with newline (same as unordered)
            html = html.replace("</li>", "\n")

            # Convert <li> items in ordered lists to "1. ", "2. "...
            n = 0

            def repl_li(_m):
                nonlocal n
                n += 1
                return f"{n}. "

            html = re.sub(r"<li>", repl_li, html)

            # 4. <br> -> \n
            html = html.replace("<br>", "\n").replace("<br />", "\n")

            return html.strip()
        except Exception as e:
            self.logger.warning("Error converting Markdown to HTML: %s", e)
            return text

    def _convert_headers_to_bold(self, text: str) -> str:
        """
        Sanitize LLM Markdown output for Telegram's legacy Markdown v1 parser.

        Telegram legacy Markdown only supports: *italic*, _italic_, `code`,
        ```code block```, and [link](url).  LLM output commonly contains
        constructs that crash the parser:

        * ``**bold**`` (double-asterisk) → converted to ``*bold*``
        * ``* item`` / ``- item`` bullet lines → converted to ``• item``
          (prevents the leading ``*`` from being parsed as an entity opener)
        * ``# Header`` lines → converted to ``*Header*``
        """
        if not text:
            return ""
        # 1. Convert **bold** / __bold__ to *bold* (single-asterisk italic)
        result = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text, flags=re.DOTALL)
        result = re.sub(r"__(.+?)__", r"_\1_", result, flags=re.DOTALL)
        # 2. Convert bullet lines (* item  /  - item  /  + item) to • item
        #    Only at line-start, so code-block content is unaffected.
        result = re.sub(r"^[ \t]*[*\-+][ \t]+", "• ", result, flags=re.MULTILINE)
        # 3. Convert Markdown headers (# … ######) to *Header*
        result = re.sub(r"^#{1,6}\s+(.*)", r"*\1*", result, flags=re.MULTILINE)
        return result

    def _strip_markdown(self, text: str) -> str:
        """
        Remove Markdown formatting characters to produce safe plain text.

        Used as the plaintext fallback when Telegram's parser rejects the
        formatted message.  All common markup tokens (* _ ` [] fenced blocks)
        are stripped, leaving the raw content readable.
        """
        if not text:
            return ""

        # Remove fenced code blocks (```...```) — keep inner content
        result = re.sub(r"```[\w]*\n?(.*?)```", r"\1", text, flags=re.DOTALL)
        # Remove inline code (`...`)
        result = re.sub(r"`([^`]*)`", r"\1", result)
        # Remove bold/italic markers (**text**, *text*, __text__, _text_)
        result = re.sub(r"\*{1,3}(.*?)\*{1,3}", r"\1", result, flags=re.DOTALL)
        result = re.sub(r"_{1,2}(.*?)_{1,2}", r"\1", result, flags=re.DOTALL)
        # Remove Markdown links [text](url) → text
        result = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", result)
        # Remove any remaining lone special chars that trip the parser
        result = re.sub(r"(?<!\\)[*_`\[\]]", "", result)
        return result

    # Backward-compat alias — kept so any external callers don't break.
    _escape_markdown_legacy = _strip_markdown

    # ─── NEW: Callback Handling Methods ───

    async def _send_suggestion_keyboard(self, message: Message, session: Any, response: Any) -> None:
        """FEAT-752: send the reply's non-action chips as an inline keyboard. Never raises."""
        # getattr: a wrapper built without __init__ (tests, subclasses) has no store; chips must not break the turn.
        if getattr(self, "_suggestion_buttons", None) is None:
            return
        chips = getattr(response, "suggestions", None) or []
        if not chips:
            return
        try:
            keyboard = await build_suggestion_keyboard(
                chips,
                self._suggestion_buttons,
                chat_id=message.chat.id,
                user_id=session.telegram_id,
            )
            if keyboard:
                await self.send_interactive_message(message.chat.id, "💡 Follow-ups:", keyboard)
        except Exception as exc:  # noqa: BLE001 — chips are best-effort
            self.logger.warning("Suggestion keyboard skipped: %s", exc)

    async def _on_suggestion_press(self, context: CallbackContext) -> CallbackResult:
        """FEAT-752: replay a stored chip prompt as a new turn for the user who received it."""
        store = self._suggestion_buttons
        token = context.payload.get("raw") if isinstance(context.payload, dict) else None
        record = await store.get(token) if (store is not None and isinstance(token, str)) else None
        if record is None:
            return CallbackResult(reply_text="⌛ This suggestion has expired.")
        if (
            record.get("user_id") != context.user_id
            or record.get("chat_id") != context.chat_id
            or not self._is_authorized(context.chat_id)
        ):
            return CallbackResult(reply_text="⛔ This suggestion is not for you.")

        query = context.raw_query
        msg = query.message if query is not None else None
        if msg is None:
            return CallbackResult(reply_text="⌛ This suggestion has expired.")

        try:
            mode = OutputMode(record.get("output_mode")) if record.get("output_mode") else OutputMode.TELEGRAM
        except ValueError:
            mode = OutputMode.TELEGRAM

        # _get_user_session reads only `.from_user`: the callback query's (the clicker), never msg.from_user (the bot).
        session = self._get_user_session(query)
        # Same gate as handle_message (`_check_authentication`): a token outlives a logout or an expired session for up
        # to `suggestion_button_ttl_s`, so a press must not run the agent for a user who is no longer signed in.
        if self.config.force_authentication and not session.authenticated:
            return CallbackResult(reply_text="⛔ You must sign in with /login to talk to me.")
        memory = self._get_or_create_memory(context.chat_id)
        with telegram_chat_scope(context.chat_id):
            response, pending = await self._invoke_agent(
                session,
                record["prompt"],
                memory=memory,
                output_mode=mode,
                message=msg,
            )
        parsed = self._parse_response(response)
        await self._send_parsed_response(msg, parsed)
        await self._send_auth_prompts(msg, session, pending)
        await self._send_suggestion_keyboard(msg, session, response)
        return CallbackResult()

    async def _handle_callback_query(self, callback_query: CallbackQuery) -> None:
        """
        Route incoming CallbackQuery to the correct agent handler.

        This is the single aiogram callback_query handler that routes
        all inline button clicks to the appropriate @telegram_callback
        handler on the agent.
        """
        data = callback_query.data
        if not data:
            await callback_query.answer("⚠️ Empty callback data")
            return

        # Match callback_data against registered prefixes
        match = self._callback_registry.match(data)
        if not match:
            self.logger.warning(
                f"Unhandled callback_data: {data!r} " f"(known prefixes: {self._callback_registry.prefixes})"
            )
            await callback_query.answer("⚠️ Unknown action")
            return

        handler_meta, payload = match
        user = callback_query.from_user

        # Build context for the handler
        context = CallbackContext(
            prefix=handler_meta.prefix,
            payload=payload,
            chat_id=(callback_query.message.chat.id if callback_query.message else 0),
            user_id=user.id if user else 0,
            message_id=(callback_query.message.message_id if callback_query.message else 0),
            username=user.username if user else None,
            first_name=user.first_name if user else None,
            raw_query=callback_query,
        )

        self.logger.info(
            f"Callback [{handler_meta.prefix}] from user "
            f"{context.user_id} ({context.display_name}): "
            f"payload={payload}"
        )

        try:
            # Answer the callback query immediately to prevent
            # Telegram's 30-second timeout for long-running handlers.
            try:
                await callback_query.answer("⏳ Processing…")
            except Exception:
                pass  # Best-effort; already expired is fine

            # Invoke the agent's callback handler
            result = await handler_meta.method(context)

            # Normalize result
            if not isinstance(result, CallbackResult):
                if isinstance(result, str):
                    result = CallbackResult(answer_text=result)
                else:
                    result = CallbackResult(answer_text="✅")

            # Apply the result to Telegram (skip re-answering the callback)
            await self._apply_callback_result(
                callback_query,
                result,
                already_answered=True,
            )

        except Exception as e:
            self.logger.error(
                f"Error in callback [{handler_meta.prefix}]: {e}",
                exc_info=True,
            )
            # Send error as a new message instead of callback answer
            # (the callback was already answered above).
            if callback_query.message:
                try:
                    await self.bot.send_message(
                        chat_id=callback_query.message.chat.id,
                        text=f"❌ Error: {str(e)[:500]}",
                    )
                except Exception:
                    pass

    async def _apply_callback_result(
        self,
        callback_query: CallbackQuery,
        result: CallbackResult,
        already_answered: bool = False,
    ) -> None:
        """Apply a CallbackResult to the Telegram conversation."""

        # 1. Answer the callback (dismisses loading spinner on the button)
        if not already_answered:
            try:
                await callback_query.answer(
                    text=result.answer_text or "",
                    show_alert=result.show_alert,
                )
            except Exception as e:
                self.logger.debug("Callback answer skipped: %s", e)

        # 2. Edit the original message if requested
        if result.edit_message and callback_query.message:
            try:
                edit_kwargs = {
                    "chat_id": callback_query.message.chat.id,
                    "message_id": callback_query.message.message_id,
                    "text": result.edit_message,
                    "parse_mode": result.edit_parse_mode,
                }
                if result.remove_keyboard:
                    edit_kwargs["reply_markup"] = None
                elif result.reply_markup is not None:
                    edit_kwargs["reply_markup"] = result.reply_markup

                await self.bot.edit_message_text(**edit_kwargs)
            except Exception as e:
                self.logger.warning("Failed to edit message: %s", e)

        # 3. Send a new reply message if requested
        if result.reply_text and callback_query.message:
            try:
                await self.bot.send_message(
                    chat_id=callback_query.message.chat.id,
                    text=result.reply_text,
                    parse_mode=result.reply_parse_mode,
                )
            except Exception as e:
                self.logger.warning("Failed to send reply: %s", e)

    async def send_interactive_message(
        self,
        chat_id: int,
        text: str,
        keyboard: dict,
        parse_mode: str = "Markdown",
    ) -> int | None:
        """
        Send a proactive message with inline keyboard to a specific chat.

        Used by agents for CRON-triggered notifications (not user-initiated).

        Args:
            chat_id: Target Telegram chat ID.
            text: Message text.
            keyboard: InlineKeyboardMarkup dict from build_inline_keyboard().
            parse_mode: Parse mode for the text.

        Returns:
            Message ID of the sent message, or None on failure.
        """
        try:
            # Convert raw dict to aiogram InlineKeyboardMarkup
            if isinstance(keyboard, dict) and "inline_keyboard" in keyboard:
                markup = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(**btn) for btn in row] for row in keyboard["inline_keyboard"]
                    ]
                )
            else:
                markup = keyboard

            msg = await self.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=markup,
                parse_mode=parse_mode,
            )
            return msg.message_id
        except Exception as e:
            self.logger.error(f"Failed to send interactive message to chat {chat_id}: {e}")
            return None
