from pathlib import Path
from navconfig import config
from navigator.handlers.types import AppHandler
# Tasker:
from navigator.background import BackgroundQueue
from navigator_auth import AuthHandler
from parrot.manager import BotManager
from parrot.conf import STATIC_DIR
from parrot.auth.pbac import setup_pbac
from parrot.auth.resolver import PBACPermissionResolver
from parrot.handlers.bots import (
    FeedbackTypeHandler,
    ChatbotFeedbackHandler,
    PromptLibraryManagement,
    UserPromptsManagement,
    ChatbotUsageHandler,
    ChatbotSharingQuestion,
)
from parrot.handlers.chat import (
    BotManagement
)
from parrot.handlers.artifacts import (
    ArtifactListView,
    ArtifactDetailView,
    ArtifactPublicHTMLView,
)
from parrot.handlers.jobs.worker import configure_job_manager
from parrot.handlers.navigator_access import guard_navigator_credentials
from parrot.handlers.scope import install_navigator_tenant_resolver
from parrot.handlers.user import UserSocketManager
from parrot.handlers.llm import LLMClient
from parrot.handlers.google_generation import GoogleGeneration
from parrot.handlers.programs import ProgramsUserHandler
## New Handlers:
from parrot.handlers.video_reel import VideoReelHandler
from parrot.handlers.flow_authoring import FlowAuthoringHandler
from parrot.handlers.lyria_music import LyriaMusicHandler
from parrot.handlers.understanding import UnderstandingHandler
from parrot.handlers.mediagen import MediaGen
# AgentCrew handlers are registered inside BotManager.setup() (gated on
# ENABLE_CREWS); no direct import/registration is needed here.
## Jira Integration:
from parrot.auth.jira_oauth import JiraOAuthManager
from parrot.integrations.telegram.combined_callback import setup_combined_auth_routes
from parrot.conf import (
    JIRA_CLIENT_ID,
    JIRA_CLIENT_SECRET,
    JIRA_REDIRECT_URI,
    default_dsn
)
from parrot.clients.factory import LLMFactory

# --- Optional components ---------------------------------------------------
# Everything below ships from an optional extra or a sibling distribution.
# A minimal install (ai-parrot + ai-parrot-server + ai-parrot-integrations)
# must still boot with `python run.py` (login + agents + chat UI), so each
# block is registered in Main.configure() only when its import succeeded.
_SKIPPED: dict[str, str] = {}

try:  # ai-parrot[db]
    from querysource.services import QuerySource
except ImportError as exc:
    QuerySource = None
    _SKIPPED['QuerySource'] = str(exc)
try:  # ai-parrot-server[scheduler]
    from parrot.scheduler import AgentSchedulerManager
    from parrot.bots.github_reviewer import GitHubReviewer
except ImportError as exc:
    AgentSchedulerManager = GitHubReviewer = None
    _SKIPPED['AgentScheduler/GitHubReviewer'] = str(exc)
try:  # ai-parrot-loaders
    from parrot.handlers.stores import VectorStoreHandler
except ImportError as exc:
    VectorStoreHandler = None
    _SKIPPED['VectorStoreHandler'] = str(exc)
try:  # parrot-formdesigner
    from parrot_formdesigner.api import setup_form_api
    from parrot_formdesigner.ui import setup_form_ui
    from parrot_formdesigner.services.registry import FormRegistry
    from parrot_formdesigner.services.storage import PostgresFormStorage
    # Audio form voice modes (FEAT-224/FEAT-236): STT transcriber + WS JWT
    # validator. TokenValidator is shared WS auth infra in parrot.core (not
    # parrot.voice.handler) so we don't drag in the VoiceBot / Gemini Live stack.
    from parrot.voice.transcriber.faster_whisper_backend import FasterWhisperBackend
    from parrot.core.ws_auth import TokenValidator
except ImportError as exc:
    FormRegistry = None
    _SKIPPED['FormDesigner'] = str(exc)
try:  # ai-parrot-pipelines
    from parrot_pipelines.handlers import PlanogramComplianceHandler
except ImportError as exc:
    PlanogramComplianceHandler = None
    _SKIPPED['PlanogramComplianceHandler'] = str(exc)


class Main(AppHandler):
    """
    Main App Handler for Parrot Application.
    """
    app_name: str = 'Parrot'
    enable_static: bool = True
    enable_pgpool: bool = True
    staticdir: str = STATIC_DIR

    def _configure_logging(self):
        """Configuración explícita de logging para aiohttp server."""
        # Obtener el logger raíz
        import logging
        root_logger = logging.getLogger()

        # Limpiar handlers existentes si los hay
        root_logger.handlers.clear()

        # Configurar el nivel del logger raíz
        root_logger.setLevel(logging.DEBUG)

    def configure(self):
        super(Main, self).configure()
        for component, reason in _SKIPPED.items():
            self.logger.info("Optional component %s not installed, skipping: %s", component, reason)
        # Serve Telegram integration assets (azure_login.html, login_multi.html,
        # etc.) straight from the source tree so the HTMLs never drift from the
        # package. Uses a dedicated /telegram/ prefix to avoid colliding with
        # the framework's /static/ route.
        from parrot.integrations.telegram import __file__ as _tg_pkg_file
        telegram_static = Path(_tg_pkg_file).parent / 'static'
        self.app.router.add_static(
            '/telegram/',
            path=telegram_static,
            name='telegram_static',
            show_index=False,
            follow_symlinks=False,
        )
        # Tasker: Background Task Manager:
        tasker = BackgroundQueue(
            app=self.app,
            max_workers=5,
            queue_size=5
        )
        # Loading QUerySource
        if QuerySource is not None:
            qry = QuerySource(lazy=False)
            qry.setup(self.app)
        # Chatbot System
        self.bot_manager = BotManager(enable_database_bots=True)
        self.bot_manager.setup(self.app)

        ## Jira OAuth Manager: BotManager.setup() already builds and registers it
        ## when JIRA_CLIENT_ID is set; only create one here if it did not.
        if self.app.get("jira_oauth_manager") is None:
            JiraOAuthManager(
                client_id=JIRA_CLIENT_ID,
                client_secret=JIRA_CLIENT_SECRET,
                redirect_uri=JIRA_REDIRECT_URI,
                app=self.app,
            ).setup()
        setup_combined_auth_routes(self.app)

        ## End of Jira OAuth setup.
        # Scheduler Manager (after bot manager):
        if AgentSchedulerManager is not None:
            self._scheduler = AgentSchedulerManager(
                bot_manager=self.bot_manager
            )
            self._scheduler.setup(app=self.app)
        # Configure Job Manager (with Redis persistence)
        configure_job_manager(self.app, use_redis=True)

        # API of feedback types:
        self.app.router.add_view(
            '/api/v1/feedback_types/{feedback_type}',
            FeedbackTypeHandler
        )
        ChatbotFeedbackHandler.configure(self.app, '/api/v1/bot_feedback')
        # Prompt Library:
        PromptLibraryManagement.configure(self.app, '/api/v1/chatbots/prompt_library')
        UserPromptsManagement.configure(self.app, '/api/v1/agents/user_prompts')
        # Questions (Usage handler, for sharing)
        ChatbotUsageHandler.configure(self.app, '/api/v1/chatbots_usage')
        self.app.router.add_view(
            '/api/v1/chatbots/questions/{sid}',
            ChatbotSharingQuestion
        )
        # Install Bot Management
        BotManagement.setup(self.app, r'/api/v1/bot_management{slash:/?}{bot:[^/]*}')
        # Tools List: now registered by BotManager.setup() (FEAT-475) so a
        # wheel install of ai-parrot-server also exposes /api/v1/agent_tools.
        # Video Understanding API:
        self.app.router.add_view(
            '/api/v1/google/understanding',
            UnderstandingHandler,
        )
        # Google Media Generation (Imagen/Veo) API:
        MediaGen.setup(self.app, "/api/v1/google/media")
        # # Example Async View for Queue:
        # self.app.router.add_view(
        #     '/api/v1/example_async',
        #     ExampleAsyncView,
        #     name='example_async'
        # )
        # MCP server lifecycle management
        # mcp_server = ParrotMCPServer(
        #     transports=["sse", "http", "websocket"],
        #     tools=WorkdayToolkit(redis_url="redis://localhost:6379/4")
        # )
        # mcp_server.setup(self.app)
        # LLM Client Routes
        self.app.router.add_view(
            '/api/v1/ai/client',
            LLMClient,
            name='llm_client'
        )
        self.app.router.add_view(
            '/api/v1/ai/client/{client_name}',
            LLMClient,
            name='llm_client_detail'
        )
        self.app.router.add_view(
            '/api/v1/ai/clients',
            LLMClient,
            name='llm_clients_list'
        )
        self.app.router.add_view(
            '/api/v1/ai/clients/models',
            LLMClient,
            name='llm_clients_models'
        )
        self.app.router.add_view(
            '/api/v1/ai/google/generation',
            GoogleGeneration,
            name='google_generation'
        )
        ws = UserSocketManager(
            self.app,
            route_prefix="/ws/userinfo",
            redis_url="redis://localhost:6379/4",
            default_channels=["information", "following"]
        )
        self.app['user_socket_manager'] = ws
        # Programs API
        self.app.router.add_view(
            '/api/v1/programs_user',
            ProgramsUserHandler,
            name='programs_user'
        )
        ## implement Video Reel Handler:
        VideoReelHandler.setup(self.app)
        ## Natural-language workflow authoring (Crew/Flow definitions):
        FlowAuthoringHandler.setup(self.app)
        ## Vector Store Handler API:
        if VectorStoreHandler is not None:
            VectorStoreHandler.setup(self.app)
        # AgentCrew Handlers are registered by BotManager.setup() when
        # ENABLE_CREWS is True (see manager.py). It owns the full crew route
        # set — CrewHandler (/api/v1/crew), CrewExecutionHandler
        # (/api/v1/crews), plus /api/v1/crew/tools and
        # /api/v1/crew/special_nodes registered *before* CrewHandler's
        # `{id:.*}` catch-all so they aren't shadowed. Registering them here
        # too would double-add the routes and raise at startup.
        # Lyria:
        self.app.router.add_view(
            "/api/v1/google/generation/music", LyriaMusicHandler
        )
        # Planogram Compliance:
        if PlanogramComplianceHandler is not None:
            PlanogramComplianceHandler.setup(self.app)

        # Artifact persistence + public infographic HTML serving (FEAT-197).
        # - list/detail: session-scoped, authenticated CRUD over artifacts.
        # - public: serves signed, frozen infographic HTML for <iframe>
        #   embedding (no session); the signed URL is minted by
        #   InfographicToolkit at persist time. ``app['artifact_store']`` is
        #   published by BotManager.setup() above, so it is already available.
        self.app.router.add_view(
            '/api/v1/threads/{session_id}/artifacts',
            ArtifactListView,
            name='artifacts_list',
        )
        self.app.router.add_view(
            '/api/v1/threads/{session_id}/artifacts/{artifact_id}',
            ArtifactDetailView,
            name='artifacts_detail',
        )
        self.app.router.add_view(
            '/api/v1/artifacts/public/{signature}/{artifact_id_html}',
            ArtifactPublicHTMLView,
            name='artifacts_public_html',
        )

        if FormRegistry is not None:
            self._setup_form_designer()
        # GitHub Reviewer webhook route — must be registered here, while
        github_hook = (
            GitHubReviewer.setup_webhook_route(self.app)
            if GitHubReviewer is not None else None
        )

        ### Auth System
        # create a new instance of Auth System
        # Credential transport filter: must run before every Navigator auth middleware.
        self.app.middlewares.append(guard_navigator_credentials)
        auth = AuthHandler()
        auth.setup(self.app)  # configure this Auth system into App.
        install_navigator_tenant_resolver(self.app)
        self.bot_manager.schedule_oauth2_startup(self.app)

        # FEAT-197: the public infographic HTML route authorises requests with
        # an HMAC signature, not a session — exclude it from the auth/ABAC
        # middlewares so the frontend can embed it in an <iframe> without a
        # session cookie. fnmatch pattern; '*' spans the signature + id.html.
        auth.add_exclude_list('/api/docs*')
        auth.add_exclude_list('/api/v1/artifacts/public/*')
        if github_hook is not None:
            auth.add_exclude_list(github_hook.url)
        # FEAT-236: the audio form WebSocket authenticates itself via the
        # Sec-WebSocket-Protocol subprotocol (a browser WS cannot send an
        # Authorization: Bearer header). Exclude it from the auth/ABAC chain so
        # the upgrade reaches AudioFormWSHandler, which does its own JWT check.
        auth.add_exclude_list('/api/v1/forms/*/audio/ws')
        # MS Agent SDK (Bot Framework) messaging endpoints authenticate inbound
        # requests with a Bot Framework JWT or an API key (x-api-key) inside
        # MSAgentSDKWrapper.handle_request — NOT a navigator session/ABAC
        # identity. Exclude them so ABAC does not flag Copilot Studio / Teams /
        # Emulator POSTs as unauthenticated. Covers every msagentsdk bot's
        # canonical route (/api/msagentsdk/<safe_id>/messages) plus the fixed
        # ``/api/messages`` path that Microsoft Copilot Studio requires (the
        # standard Bot Framework endpoint a bot exposes via ``endpoint``).
        # Exclude the whole MS Agent SDK surface, not just the messaging
        # endpoints: health/manifest/card probes and any future sub-routes
        # authenticate themselves (Bot Framework JWT / x-api-key) rather than
        # via the navigator session/ABAC chain.
        auth.add_exclude_list('/api/msagentsdk/*')
        auth.add_exclude_list('/api/messages')
        # A2A protocol + discovery surface. These static patterns cover the
        # default ``/a2a`` base_path and the root-level well-known URIs.
        # Non-default base_paths (custom config or collision-avoidance
        # suffixes) are added dynamically by IntegrationBotManager when each
        # A2A agent is mounted — see ``_start_a2a_bot()`` in manager.py.
        auth.add_exclude_list('/a2a')
        auth.add_exclude_list('/a2a/*')
        auth.add_exclude_list('/.well-known/*')

        # PBAC setup — navigator-auth Rust evaluator bug is now fixed.
        # BotManager.setup(app) above already ran setup_pbac() (via
        # setup_dataplane_guard, using PARROT_PBAC_POLICY_DIR), so app['abac']
        # is registered before AgentRegistry.setup(app) reads it on startup.
        # setup_pbac() is idempotent per app: this call reuses that PDP and
        # its evaluator (policy_dir/cache_ttl below only apply if it did not).
        policy_dir = self.app.get('policy_dir') or config.get('POLICY_DIR', fallback='policies')
        pdp, evaluator, guardian = setup_pbac(
            self.app,
            policy_dir=policy_dir,
            cache_ttl=int(config.get('PBAC_CACHE_TTL', fallback=30)),
        )
        if evaluator is not None:
            resolver = PBACPermissionResolver(evaluator=evaluator)
            self.app['pbac_resolver'] = resolver
            self.logger.info(
                "PBAC enabled: Guardian registered, PBACPermissionResolver active."
            )
        else:
            self.logger.info(
                "PBAC not configured — using default resolver (AllowAll)."
            )

    def _setup_form_designer(self):
        """Mount parrot-formdesigner (only called when it is installed)."""
        # parrot-formdesigner: shared FormRegistry + REST API + HTML/Telegram UI.
        # protect_pages=False — page auth is handled client-side via JWT in
        # localStorage (see examples/forms/form_server.py).
        # FormRegistry self-registers as app['form_registry'] and hooks
        # on_startup / on_shutdown signals automatically (FEAT-185).
        storage = PostgresFormStorage(
            dsn=default_dsn,
            schema="navigator",
            table_name="form_schemas",
            tenant=None,
        )
        form_registry = FormRegistry(app=self.app, storage=storage)
        form_llm_client = LLMFactory.create(
            "google"
        )
        # FEAT-236: pass transcriber + token_validator so the audio WS endpoint
        # (/api/v1/forms/{form_id}/audio/ws) is actually mounted. Without any of
        # synthesizer/transcriber/token_validator the route guard in
        # setup_form_api skips registration. The Whisper model loads lazily on
        # the first audio frame, and TokenValidator() validates the WS JWT
        # against navigator_auth's SECRET_KEY (same token as the login session).
        setup_form_api(
            self.app,
            form_registry,
            client=form_llm_client,
            base_path="/api/v1",
            transcriber=FasterWhisperBackend(
                model_size=config.get("WHISPER_MODEL_SIZE", fallback="base"),
                device=config.get("WHISPER_DEVICE", fallback="cuda"),
                compute_type=config.get("WHISPER_COMPUTE_TYPE", fallback="float16"),
            ),
            token_validator=TokenValidator(),
        )
        setup_form_ui(
            self.app,
            form_registry,
            base_path="",
            protect_pages=False,
        )

    async def on_startup(self, app):
        """
        on_startup.
        description: Signal for customize the response when server is started
        """
        app['websockets'] = []
        # FormRegistry lifecycle (pool creation, DDL, cache hydration) is
        # handled automatically by FormRegistry.on_startup via aiohttp signals
        # (FEAT-185). No manual form-storage setup needed here.

    async def on_shutdown(self, app):
        """
        on_shutdown.
        description: Signal for customize the response when server is shutting down
        """
        if manager := app.get('o365_auth_manager'):
            await manager.shutdown()
        await self._shutdown_default_executor()

    @staticmethod
    async def _shutdown_default_executor(timeout: float = 3.0) -> None:
        """Retire the event loop's default ``ThreadPoolExecutor`` while the loop lives.

        Blocking work offloaded with ``run_in_executor(None, ...)`` /
        ``asyncio.to_thread`` spawns non-daemon pool workers (``uvloop_0`` under
        uvloop). Navigator closes the loop without ``asyncio.run``'s
        ``shutdown_default_executor()`` step, so an idle worker outlives the
        server and is reported as a shutdown survivor. An *idle* one is
        harmless, but one still running a blocking call would stall the
        interpreter's non-daemon join — so drain the pool here, bounded, while
        the loop is still running and can await it.
        """
        import asyncio
        import logging

        loop = asyncio.get_running_loop()
        try:
            # Both bounds are load-bearing under uvloop. Its
            # shutdown_default_executor() awaits the pool join UNBOUNDED, so
            # wait_for supplies the outer bound; and its own `timeout`
            # argument governs the thread.join() that runs in the `finally`
            # as that cancellation unwinds, which is otherwise unbounded too.
            # Worst case is therefore ~2x timeout. A worker stuck in a
            # blocking call cannot be killed either way — run.py's hard exit
            # reaps it — but the wait stays bounded and the cause gets named.
            await asyncio.wait_for(
                loop.shutdown_default_executor(timeout=timeout), timeout
            )
        except TimeoutError:
            logging.getLogger(__name__).warning(
                "Default executor did not drain in %ss; leaving it to process exit.",
                timeout,
            )
