import asyncio
import textwrap
from typing import Dict, List, Tuple, Any, Optional, Union, Callable, Literal
from datetime import datetime
import uuid
from pathlib import Path
import aiofiles
import pandas as pd
from navconfig import BASE_DIR
from navconfig.logging import logging
from ..models.responses import AIMessage, AgentResponse
from .chatbot import Chatbot
from .prompts import AGENT_PROMPT
from .prompts.builder import PromptBuilder
from ..tools.abstract import AbstractTool
from ..tools.json_tool import ToJsonTool
from ..tools.pythonpandas import PythonPandasTool
from ..tools.agent import AgentTool, AgentContext
from ..models.google import ConversationalScriptConfig, FictionalSpeaker
from ..models.outputs import SpeakerConfig, SpeechGenerationPrompt
from ..outputs.formats.text import markdown_to_plain
from ..interfaces.file.session import SessionFileStore
from ..utils.helpers import current_context

# MCP Integration
from ..mcp import MCPServerConfig, create_http_mcp_server, create_local_mcp_server, create_api_key_mcp_server

from ..conf import STATIC_DIR, AGENTS_DIR
from ..notifications import NotificationMixin
from ..memory import AnswerMemory
from parrot.memory.agent_memory import AgentMemoryMixin

SpeechBackend = Literal["gemini", "google_tts", "supertonic", "aws_polly"]
SpeechMode = Literal["script", "verbatim"]

_SPEECH_TO_TTS_BACKEND = {"google_tts": "google", "supertonic": "supertonic", "aws_polly": "polly"}
_NATIVE_MIME = {"google": "audio/wav", "supertonic": "audio/wav", "polly": "audio/mpeg"}
_MIME_EXT = {"audio/wav": "wav", "audio/mpeg": "mp3", "audio/ogg": "ogg", "audio/pcm": "pcm"}

#: FEAT-1002 (TASK-6305): short, literal, cacheable bootstrap appended to the
#: system prompt when ``a2ui_authoring=True``. Kept under 1,000 characters so
#: provider prompt caching stays effective; never substituted (``literal=True``).
_A2UI_AUTHORING_BOOTSTRAP = (
    "## A2UI Authoring\n"
    "You can author A2UI surfaces (dashboards, widgets, infographics, adaptive cards).\n"
    "Before emitting any A2UI JSON:\n"
    "1. Call `a2ui_load_skill` (name: parrot-a2ui-authoring) to load the authoring rules.\n"
    "2. Call `a2ui_describe_catalog` for the target catalog's components and constraints.\n"
    "3. Build one full createSurface envelope and call `a2ui_validate_surface` on it.\n"
    "Only emit the envelope after validation succeeds; fix every reported issue first.\n"
    "Use `a2ui_read_skill_asset` to read bundled examples referenced by the skill."
)

#: Tool names installed by the A2UI authoring toolkit (prefixed by ``a2ui_``).
_A2UI_AUTHORING_TOOL_NAMES: Tuple[str, ...] = (
    "a2ui_load_skill",
    "a2ui_read_skill_asset",
    "a2ui_describe_catalog",
    "a2ui_validate_surface",
)


class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):
    """Represents an Agent in Navigator.

    Agents are chatbots that can access to Tools and execute commands.
    Each Agent has a name, a role, a goal, a backstory,
    and an optional language model (llm).

    These agents are designed to interact with structured and unstructured data sources.

    Features:
    - Built-in MCP server support (no separate mixin needed)
    - Can connect to HTTP, OAuth, API-key authenticated, and local MCP servers
    - Automatic tool registration from MCP servers
    - Compatible with all existing agent functionality
    - Notification capabilities through various channels (e.g., email, Slack, Teams)
    """

    #: FEAT-538: optional durable task-memory runtime. ``None`` keeps the
    #: agent exactly as it was — nothing is connected, scheduled or
    #: imported. A host sets this to a
    #: :class:`~parrot.tools.working_memory.task_memory.config.TaskMemoryRuntime`
    #: before ``configure()`` to opt in.
    task_memory_runtime: Optional[Any] = None

    #: FEAT-1002 (TASK-6305): opt-in A2UI authoring activation. ``False``
    #: (default) leaves the agent completely untouched — no ``parrot_tools``
    #: import, no tools, no prompt text. ``True`` lazily installs one
    #: per-instance ``A2UIAuthoringToolkit`` and a short literal prompt
    #: bootstrap during ``configure()``.
    a2ui_authoring: bool = False

    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    _agent_response = AgentResponse
    speech_context: str = ""
    speech_system_prompt: str = ""
    podcast_system_instruction: str = None
    speech_length: int = 20  # Default length for the speech report
    num_speakers: int = 1  # Default number of speakers for the podcast
    speech_backend: SpeechBackend = "gemini"
    speech_mode: SpeechMode = "script"
    speech_voice: Optional[str] = None
    speech_language: Optional[str] = None
    speech_format: Optional[str] = None
    speech_tts_options: Dict[str, Any] = {}
    speakers: Dict[str, str] = {
        "interviewer": {"name": "Lydia", "role": "interviewer", "characteristic": "Bright", "gender": "female"},
        "interviewee": {"name": "Brian", "role": "interviewee", "characteristic": "Informative", "gender": "male"},
    }
    max_tokens: int = None  # Use default max tokens from Chatbot
    report_template: str = "report_template.html"
    system_prompt_template: str = AGENT_PROMPT

    def __init__(
        self,
        name: str = "Agent",
        agent_id: Optional[str] = None,
        use_llm: str = "google",
        llm: str = None,
        tools: List[AbstractTool] = None,
        system_prompt: str = None,
        human_prompt: str = None,
        use_tools: bool = True,
        instructions: Optional[str] = None,
        dataframes: Optional[Dict[str, pd.DataFrame]] = None,
        **kwargs,
    ):
        # to work with dataframes:
        self.dataframes = dataframes or {}
        self._dataframe_info_cache = None
        # Copy the class-level default so per-instance mutation (e.g. a caller
        # doing `agent.speech_tts_options["polly_engine"] = ...`) never leaks
        # across every BasicAgent instance sharing the class attribute.
        self.speech_tts_options = dict(self.speech_tts_options)
        # Resolve agent_id BEFORE _get_default_tools(), which reads self.agent_id (e.g. PandasAgent).
        self.agent_id = agent_id or self.agent_id or self._default_agent_id(name=name)
        self.agent_name = self.agent_name or name
        # FEAT-1002 (TASK-6305): consume a2ui_authoring from kwargs so it never
        # leaks into super().__init__ / provider kwargs. An explicit value
        # (including False) overrides a subclass's class-attribute default.
        if "a2ui_authoring" in kwargs:
            authoring_flag = kwargs.pop("a2ui_authoring")
        else:
            authoring_flag = self.a2ui_authoring
        if not isinstance(authoring_flag, bool):
            raise ValueError(f"a2ui_authoring must be a bool, got {type(authoring_flag).__name__}: {authoring_flag!r}")
        self.a2ui_authoring = authoring_flag
        self._a2ui_authoring_toolkit: Optional[Any] = None
        for memory_option in (
            "enable_episodic_memory",
            "enable_user_memory",
            "enable_brain",
            "agent_memory_config",
        ):
            if memory_option in kwargs:
                setattr(self, memory_option, kwargs.pop(memory_option))
        tools = self._get_default_tools(tools, use_tools=use_tools)
        super().__init__(
            name=name,
            agent_id=agent_id,
            llm=llm,
            use_llm=use_llm,
            system_prompt=system_prompt,
            human_prompt=human_prompt,
            tools=tools,
            use_tools=use_tools,
            **kwargs,
        )
        # Default to composable PromptBuilder for agents unless:
        # 1. A custom system_prompt was given (legacy caller expects legacy behavior)
        # 2. An explicit prompt_builder or prompt_preset was already set by super()
        if system_prompt is None and getattr(self, "_prompt_builder", None) is None:
            self._prompt_builder = PromptBuilder.agent()
        if instructions:
            self.goal = instructions
        self.enable_tools = True  # Enable tools by default
        self.operation_mode = "agentic"  # Default operation mode
        self.auto_tool_detection = True  # Enable auto tool detection by default
        ##  Logging:
        self.logger = logging.getLogger(f"{self.name}.Agent")
        ## Google GenAI Client (for multi-modal responses and TTS generation):
        if self._llm_raw is None:
            # FEAT-523 (TASK-2846): lazy import — core must not import a
            # provider client at module scope (AC-3). issue:93f86dab44e5:
            # only import/construct the Google default when no explicit llm
            # was requested. Previously this ran on every construction, so
            # BasicAgent(llm="anthropic:...") still imported google-genai and
            # raised when that satellite was absent, even though Google was
            # never the resolved provider.
            from ..clients.google import GoogleGenAIClient

            self.client = GoogleGenAIClient()
            # Initialize the underlying AbstractBot LLM with the same client.
            if not self._llm:
                self._llm = self.client
        else:
            model_arg = self._llm_model if self._llm_model_explicit else None
            self.client = self.configure_llm(
                llm=self._llm_raw,
                model=model_arg,
                **self._llm_kwargs,
            )
            self._llm = self.client
        # install agent-specific tools:
        extra_tools = self.agent_tools()
        if extra_tools:
            # Fix: Ensure self.tools is initialized
            if not hasattr(self, "tools") or self.tools is None:
                self.tools = []

            self.tools.extend(extra_tools)
            try:
                self.tool_manager.register_tools(extra_tools)
            except Exception as exc:  # pragma: no cover - defensive
                self.logger.error("Failed to register agent tools: %s", exc, exc_info=True)
        # Initialize MCP support
        self._mcp_initialized = True
        self.answer_memory = AnswerMemory(agent_id=self.agent_id)
        # Auto-inject answer_memory into any registered WorkingMemoryToolkit.
        # Lazy import avoids circular dependencies and keeps working_memory optional.
        self._inject_answer_memory_into_toolkits()
        # Bridge REPL/pandas tool namespaces into WorkingMemoryToolkit so the
        # LLM can `import_from_tool` DataFrames the agent loaded (e.g. datasets).
        # FEAT-380 (TASK-1944): this now needs an async round-trip to each
        # REPL tool's worker (`snapshot()`), so it can't run here in `__init__`
        # — deferred to `configure()`, the framework's own async setup hook.

    async def configure(self, app=None) -> None:
        """Async setup hook (overrides ``Chatbot.configure``).

        FEAT-380 (TASK-1944): wiring REPL/pandas tool namespaces into any
        registered ``WorkingMemoryToolkit`` needs an async round-trip to each
        tool's worker process (``snapshot()``) and therefore cannot run in
        the synchronous ``__init__`` anymore — it runs here instead, after
        the base configuration completes.

        FEAT-1002 (TASK-6305): the A2UI authoring toolkit and prompt bootstrap
        install BEFORE ``super().configure(app)`` so both the normal and the
        streaming prompt paths see the four ``a2ui_*`` tools and the bootstrap.
        """
        if not self.configure_is_noop(app):
            await self._configure_a2ui_authoring()
        await super().configure(app)
        if self.configure_skipped:
            return
        if self._llm is not None:
            self.client = self._llm
        await self._wire_tool_namespaces_into_working_memory()
        await self._start_task_memory_runtime()
        self._adopt_task_memory_from_toolkits()

    async def _configure_a2ui_authoring(self) -> None:
        """Install the instance's read-only authoring toolkit and one short bootstrap when opted in.

        Missing dependency/assets, invalid flag or occupied names fail clearly; no auto-install,
        shared skill mutation or duplicate registration. Disabled instances return without imports.
        """
        # Strict bool validation (a post-__init__ mutation must not sneak a
        # truthy string/int through): ``isinstance(1, bool)`` is False while
        # ``isinstance(True, int)`` is True, so bool-checks reject 1/0/"false".
        if not isinstance(self.a2ui_authoring, bool):
            raise ValueError(
                f"a2ui_authoring must be a bool, got {type(self.a2ui_authoring).__name__}: {self.a2ui_authoring!r}"
            )
        if not self.a2ui_authoring:
            # Disabled: zero parrot_tools imports, zero tool/prompt mutation.
            return
        if self._a2ui_authoring_toolkit is None:
            # Lazy import: core must never import the optional satellite at
            # module scope (circular dependency + disabled-agent isolation).
            try:
                from parrot_tools.a2ui_authoring import A2UIAuthoringToolkit
            except ImportError as exc:
                raise RuntimeError(
                    "a2ui_authoring=True requires the optional 'ai-parrot-tools' package "
                    f"(parrot_tools.a2ui_authoring), which could not be imported: {exc}. "
                    "Install it with `uv add ai-parrot-tools` or set a2ui_authoring=False."
                ) from exc
            toolkit = A2UIAuthoringToolkit(skill_max_tokens=getattr(self, "skill_max_tokens", None))
            # Open (parse the bundled skill) BEFORE mutating any tool/prompt
            # state: a missing/invalid/oversize bundle fails with zero
            # partial registration.
            await toolkit._ensure_open()
            # Atomic collision preflight: ALL four names must be free before
            # ANY tool is registered, so a conflict never leaves a partial set.
            occupied = [name for name in _A2UI_AUTHORING_TOOL_NAMES if self.tool_manager.get_tool(name) is not None]
            if occupied:
                raise RuntimeError(
                    "a2ui_authoring cannot install its toolkit: tool name(s) already registered: "
                    f"{occupied}. Rename the conflicting tool(s) or set a2ui_authoring=False. "
                    "No a2ui_* tool was registered and the prompt was not modified."
                )
            self.tool_manager.register_toolkit(toolkit)
            self._a2ui_authoring_toolkit = toolkit
        # Prompt bootstrap: one short literal cacheable REQUEST-phase layer,
        # added by name so PromptBuilder.add replaces idempotently. Legacy
        # callers (explicit system_prompt=..., no builder) get the exact same
        # constant appended once to system_prompt_template.
        builder = getattr(self, "_prompt_builder", None)
        if builder is not None:
            from .prompts.layers import LayerPriority, PromptLayer, RenderPhase

            builder.add(
                PromptLayer(
                    name="a2ui_authoring",
                    priority=LayerPriority.CUSTOM,
                    template=_A2UI_AUTHORING_BOOTSTRAP,
                    phase=RenderPhase.REQUEST,
                    cacheable=True,
                    literal=True,
                )
            )
        elif _A2UI_AUTHORING_BOOTSTRAP not in self.system_prompt_template:
            self.system_prompt_template = f"{self.system_prompt_template}\n\n{_A2UI_AUTHORING_BOOTSTRAP}"

    async def _start_task_memory_runtime(self) -> None:
        """Start the durable task-memory runtime, when one is configured.

        Inert unless the host set ``task_memory_runtime``. Startup is
        deliberately allowed to FAIL the configure call: a durable
        deployment whose database or migration is missing must not come
        up pretending to be durable — that is the failure mode the whole
        feature exists to prevent, and it stays invisible until a restart.

        Note that this does not invent a scope. A scope is per
        user/session and is not known at configure time, so wiring a
        toolkit to the runtime is the host's call, via
        ``WorkingMemoryToolkit.from_runtime(runtime, scope)``.
        """
        runtime = getattr(self, "task_memory_runtime", None)
        if runtime is None or getattr(runtime, "is_running", False):
            return
        await runtime.start()
        self.logger.debug("Started task-memory runtime (durable=%s)", getattr(runtime.config, "durable", False))

    def _iter_toolkit_owners(self) -> "list[Any]":
        """Return each registered toolkit owner once, in registration order.

        Resolves owners through ``parrot.tools.manager.get_toolkit_owner`` so a
        toolkit registered as N wrapped ``ToolkitTool``s appears exactly once.
        """
        tool_manager = getattr(self, "tool_manager", None)
        if tool_manager is None:
            return []
        from parrot.tools.manager import get_toolkit_owner

        if hasattr(tool_manager, "get_tools"):
            tools = tool_manager.get_tools()
            tool_iter = tools.values() if isinstance(tools, dict) else tools
        elif hasattr(tool_manager, "all_tools"):
            tool_iter = tool_manager.all_tools()
        else:
            tool_iter = getattr(tool_manager, "_tools", {}).values()
        owners: "list[Any]" = []
        seen: set[int] = set()
        for tool in tool_iter:
            owner = get_toolkit_owner(tool)
            if owner is None or id(owner) in seen:
                continue
            seen.add(id(owner))
            owners.append(owner)
        return owners

    def _adopt_task_memory_from_toolkits(self) -> None:
        """Adopt the task memory of a registered WorkingMemoryToolkit.

        Task memory is configured on the toolkit (``task_memory=``), which
        is where the stores and scope already live. Rather than have the
        bot build a second one — two composition roots over the same
        stores is exactly how a selection and a journal drift apart — the
        bot simply points at the toolkit's.

        Inert when no toolkit is registered or none has task memory
        enabled: ``self.task_memory`` stays ``None`` and every turn-context
        helper short-circuits (AC13). Mirrors the discovery pattern of
        :meth:`_inject_answer_memory_into_toolkits`, including its lazy
        import, so working_memory stays an optional dependency.
        """
        tool_manager = getattr(self, "tool_manager", None)
        if tool_manager is None:
            return
        try:
            from parrot.tools.working_memory import WorkingMemoryToolkit
        except ImportError:
            return

        for owner in self._iter_toolkit_owners():
            if not isinstance(owner, WorkingMemoryToolkit):
                continue
            task_memory = getattr(owner, "_task_memory", None)
            if task_memory is None:
                continue
            self.task_memory = task_memory
            self.logger.debug(
                "Adopted task memory from WorkingMemoryToolkit '%s'",
                getattr(owner, "name", owner),
            )
            return

    def _inject_answer_memory_into_toolkits(self) -> None:
        """Auto-inject self.answer_memory into any registered WorkingMemoryToolkit.

        Iterates the tool manager's registered tools. When a WorkingMemoryToolkit
        is found whose ``_answer_memory`` is None, sets it to ``self.answer_memory``.
        Explicit wiring (toolkit constructed with answer_memory=...) takes precedence
        and is never overwritten.

        Uses a lazy import to avoid circular dependencies and keep working_memory
        an optional dependency.
        """
        tool_manager = getattr(self, "tool_manager", None)
        if tool_manager is None:
            return
        try:
            from parrot.tools.working_memory import WorkingMemoryToolkit
        except ImportError:
            return
        for owner in self._iter_toolkit_owners():
            if isinstance(owner, WorkingMemoryToolkit) and owner._answer_memory is None:
                owner._answer_memory = self.answer_memory
                self.logger.debug(
                    "Auto-injected answer_memory into WorkingMemoryToolkit '%s'",
                    getattr(owner, "name", owner),
                )

    async def _wire_tool_namespaces_into_working_memory(self) -> None:
        """Bridge REPL-family tool namespaces into any WorkingMemoryToolkit.

        ``WorkingMemoryToolkit.import_from_tool`` / ``list_tool_dataframes``
        resolve DataFrames through a ``tool_locals_registry`` mapping
        ``{tool_name: namespace_dict}``. PandasAgent (and any agent that
        explicitly wires arbitrary Python execution) keeps its live DataFrames
        in a :class:`PythonPandasTool` / :class:`PythonREPLTool` namespace.
        Without this bridge the catalog is isolated and the LLM gets
        ``"not registered. Available: []"`` when it tries to import data.

        FEAT-380 (TASK-1944): the namespace now lives in each tool's worker
        process, reachable only via the async ``snapshot()`` namespace API —
        ``.locals`` on the host instance is a stale, construction-time-only
        snapshot (a live cross-process reference is impossible; the spec
        explicitly rejects a compatibility dict-proxy). Wiring therefore
        stores a **snapshot frozen at capture time** rather than a live
        reference: DataFrames the agent loads AFTER this call runs (e.g.
        lazily-fetched datasets) are NOT automatically visible — this is a
        deliberate, spec-decided behavior change from the old live-reference
        semantics, not an oversight. Called from ``configure()`` (the async
        setup hook), not ``__init__``, since it needs to await each tool's
        worker round-trip. Keyed by ``type(tool).__name__`` so the LLM passes
        the same name it sees from ``list_tool_dataframes``. Note:
        ``PythonREPLTool`` is no longer a default tool — agents add it
        explicitly — so we match whatever REPL-family tool is actually
        present. Explicitly-wired registry keys are never overwritten.
        """
        tool_manager = getattr(self, "tool_manager", None)
        if tool_manager is None:
            return
        try:
            from parrot.tools.working_memory import WorkingMemoryToolkit
            from parrot.tools.pythonrepl import PythonREPLTool
        except ImportError:
            return
        if hasattr(tool_manager, "get_tools"):
            tools = tool_manager.get_tools()
            tool_iter = list(tools.values()) if isinstance(tools, dict) else list(tools)
        elif hasattr(tool_manager, "all_tools"):
            tool_iter = list(tool_manager.all_tools())
        else:
            tool_iter = list(getattr(tool_manager, "_tools", {}).values())

        wm_toolkits = [t for t in tool_iter if isinstance(t, WorkingMemoryToolkit)]
        if not wm_toolkits:
            return
        repl_tools = [t for t in tool_iter if isinstance(t, PythonREPLTool) and callable(getattr(t, "snapshot", None))]
        if not repl_tools:
            return
        for wm in wm_toolkits:
            for tool in repl_tools:
                key = type(tool).__name__
                # Respect explicit wiring; only fill in missing namespaces.
                if key not in wm._tool_locals:
                    wm._tool_locals[key] = await tool.snapshot()
                    self.logger.debug(
                        "Wired %s namespace into WorkingMemoryToolkit '%s'",
                        key,
                        getattr(wm, "name", wm),
                    )

    def _session_store(self) -> SessionFileStore:
        """Return the lazily-built per-agent session file store."""
        store = getattr(self, "_session_file_store", None)
        if store is None:
            store = SessionFileStore()
            self._session_file_store = store
        return store

    async def handle_files(self, attachments: Dict[str, Any]) -> Dict[str, Any]:
        """Persist every uploaded file and register the tabular ones as DataFrames.

        HARD CUT (FEAT-639): previously returned List[str] of DataFrame names.

        Args:
            attachments: Mapping of filename to aiohttp FileField, file-like object,
                or raw bytes.

        Returns:
            {"dataframes": [str, ...],          # slugs registered via add_dataframe
              "files": [dict, ...],             # SessionFileRecord dicts, attachable by file_id
              "errors": [{"filename": str, "error": str}, ...]}
        """
        try:
            from slugify import slugify
        except ImportError:
            # simple fallback if slugify is not available
            def slugify(text):
                return "".join(c if c.isalnum() else "_" for c in text).lower()

        result: Dict[str, Any] = {"dataframes": [], "files": [], "errors": []}
        if not attachments:
            return result

        ctx = current_context()
        session_id = getattr(ctx, "session_id", None) if ctx is not None else None

        for filename, file_data in attachments.items():
            try:
                # Handle aiohttp FileField objects
                if hasattr(file_data, "file"):
                    content = file_data.file.read()
                elif hasattr(file_data, "read"):
                    content = file_data.read()
                else:
                    content = file_data

                if not isinstance(content, bytes):
                    content = content.encode("utf-8")

                # Persist first: the bytes must survive even if parsing fails.
                if session_id:
                    record = await self._session_store().put_bytes(str(session_id), filename, content, origin="upload")
                    result["files"].append(record.model_dump(mode="json"))
                else:
                    result["errors"].append({"filename": filename, "error": "no bound session"})

                # Determine file type and read into DataFrame
                import io

                file_obj = io.BytesIO(content)
                df = None
                if filename.lower().endswith((".xlsx", ".xls")):
                    df = pd.read_excel(file_obj)
                elif filename.lower().endswith(".csv"):
                    df = pd.read_csv(file_obj)

                if df is not None:
                    # Generate slug for dataframe name
                    name_base = filename.rsplit(".", 1)[0]
                    slug = slugify(name_base).replace("-", "_")

                    # Add to this agent
                    self.add_dataframe(df, name=slug)
                    result["dataframes"].append(slug)
                    self.logger.info(f"Added DataFrame from file {filename} as '{slug}'")

            except Exception as e:
                self.logger.error(f"Error processing file {filename}: {e}", exc_info=True)
                result["errors"].append({"filename": filename, "error": str(e)})

        return result

    def _get_default_tools(
        self,
        tools: Optional[list],
        *,
        use_tools: bool = True,
    ) -> List[AbstractTool]:
        """Return Agent-specific tools."""
        base_tools: List[AbstractTool] = list(tools) if tools else []
        if not use_tools:
            return base_tools
        # NOTE: Arbitrary Python execution (PythonREPLTool) is intentionally NOT
        # provided by BasicAgent. Letting every LLM-driven agent run arbitrary
        # Python is a security risk. Agents that genuinely need it (e.g. data
        # agents using the sandboxed `python_repl_pandas`) wire their own tool
        # explicitly, and trusted callers can still pass one via `tools=[...]`.
        base_tools.append(ToJsonTool())
        return base_tools

    def agent_tools(self) -> List[AbstractTool]:
        """Return the agent-specific tools."""
        return []

    def set_response(self, response: AgentResponse):
        """Set the response for the agent."""
        self._agent_response = response

    def _create_filename(self, prefix: str = "report", extension: str = "pdf") -> str:
        """Create a unique filename for the report."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{prefix}_{timestamp}.{extension}"

    async def save_document(
        self,
        content: str,
        prefix: str = "report",
        extension: str = "txt",
        directory: Optional[Path] = None,
        subdir: str = "documents",
    ) -> None:
        """Save the document to a file."""
        report_filename = self._create_filename(prefix=prefix, extension=extension)
        if not directory:
            directory = STATIC_DIR.joinpath(self.agent_id, subdir)
        try:
            async with aiofiles.open(directory.joinpath(report_filename), "w") as report_file:
                await report_file.write(content)
        except Exception as e:
            self.logger.error(f"Failed to save document {report_filename}: {e}")

    async def open_prompt(self, prompt_file: str = None) -> str:
        """
        Opens a prompt file and returns its content.
        """
        if not prompt_file:
            raise ValueError("No prompt file specified.")
        file = AGENTS_DIR.joinpath(self.agent_id, "prompts", prompt_file)
        try:
            async with aiofiles.open(file, "r") as f:
                content = await f.read()
            return content
        except Exception as e:
            self.logger.error(f"Failed to read prompt file {prompt_file}: {e}")
            return None

    async def open_query(self, query: str, directory: Optional[Path] = None, **kwargs) -> str:
        """
        Opens a query string and formats it with provided keyword arguments.
        """
        if not query:
            raise ValueError("No query specified.")
        if not directory:
            directory = AGENTS_DIR.joinpath(self.agent_id, "queries")
        try:
            query_file = directory.joinpath(query)
            return query_file.read_text().format(**kwargs)
        except Exception as e:
            self.logger.error(f"Failed to format query: {e}")
            return None

    async def generate_report(
        self, prompt_file: str, save: bool = False, directory: Optional[Path] = None, **kwargs
    ) -> Tuple[AIMessage, AgentResponse]:
        """Generate a report based on the provided prompt."""
        try:
            query = await self.open_prompt(prompt_file)
            query = textwrap.dedent(query)
        except (ValueError, RuntimeError) as e:
            self.logger.error(f"Error opening prompt file: {e}")
            return str(e)
        # Format the question based on keyword arguments:
        question = query.format(**kwargs)
        if not directory:
            directory = STATIC_DIR.joinpath(self.agent_id, "documents")
        try:
            response = await self.invoke(
                question=question,
            )
            # Create the response object
            final_report = response.output.strip()
            if not final_report:
                raise ValueError("The generated report is empty.")
            response_data = self._agent_response(
                session_id=response.turn_id,
                data=final_report,
                agent_name=self.name,
                agent_id=self.agent_id,
                response=response,
                status="success",
                created_at=datetime.now(),
                output=response.output,
                **kwargs,
            )
            # before returning, we can save the report if needed:
            if save:
                try:
                    report_filename = self._create_filename(prefix="report", extension="txt")
                    async with aiofiles.open(directory.joinpath(report_filename), "w") as report_file:
                        await report_file.write(final_report)
                    response_data.document_path = report_filename
                    self.logger.info(f"Report saved as {report_filename}")
                except Exception as e:
                    self.logger.error(f"Error saving report: {e}")
            return response, response_data
        except Exception as e:
            self.logger.error(f"Error generating report: {e}")
            return str(e)

    async def save_transcript(
        self,
        transcript: str,
        filename: str = None,
        prefix: str = "transcript",
        directory: Optional[str] = None,
        subdir="transcripts",
    ) -> str:
        """Save the transcript to a file."""
        if not directory:
            directory = STATIC_DIR.joinpath(self.agent_id, subdir)
        directory.mkdir(parents=True, exist_ok=True)
        # Create a unique filename if not provided
        if not filename:
            filename = self._create_filename(prefix=prefix, extension="txt")
        file_path = directory.joinpath(filename)
        try:
            async with aiofiles.open(file_path, "w") as f:
                await f.write(transcript)
            self.logger.info(f"Transcript saved to {file_path}")
            return file_path
        except Exception as e:
            self.logger.error(f"Error saving transcript: {e}")
            raise RuntimeError(f"Failed to save transcript: {e}") from e

    async def pdf_report(
        self,
        content: str,
        filename_prefix: str = "report",
        directory: Optional[Path] = None,
        title: str = None,
        **kwargs,
    ) -> str:
        """Generate a report based on the provided prompt."""
        # Create a unique filename for the report
        from parrot_tools.pdfprint import PDFPrintTool

        if not directory:
            directory = STATIC_DIR.joinpath(self.agent_id, "documents")
        pdf_tool = PDFPrintTool(templates_dir=BASE_DIR.joinpath("templates"), output_dir=directory)
        return await pdf_tool.execute(
            text=content,
            template_vars={"title": title or "Report"},
            template_name=self.report_template,
            file_prefix=filename_prefix,
        )

    async def markdown_report(
        self,
        content: str,
        filename: Optional[str] = None,
        filename_prefix: str = "report",
        directory: Optional[Path] = None,
        subdir: str = "documents",
        **kwargs,
    ) -> str:
        """Saving Markdown report based on provided file."""
        # Create a unique filename for the report
        if not directory:
            directory = STATIC_DIR.joinpath(self.agent_id, subdir)
        directory.mkdir(parents=True, exist_ok=True)
        # Create a unique filename if not provided
        if not filename:
            filename = self._create_filename(prefix=filename_prefix, extension="md")
        file_path = directory.joinpath(filename)
        try:
            async with aiofiles.open(file_path, "w") as f:
                await f.write(content)
            self.logger.info(f"Transcript saved to {file_path}")
            return file_path
        except Exception as e:
            self.logger.error(f"Error saving transcript: {e}")
            raise RuntimeError(f"Failed to save transcript: {e}") from e

    def _resolve_speech_route(self, tts_backend: Optional[str], speech_mode: Optional[str]) -> tuple[str, str]:
        """Resolve and validate the selected speech backend and mode.

        Args:
            tts_backend: Per-call backend override.
            speech_mode: Per-call mode override.

        Returns:
            The validated backend and mode.

        Raises:
            ValueError: If either selector has an unsupported value.
        """
        backend = tts_backend or self.speech_backend or "gemini"
        mode = speech_mode or self.speech_mode or "script"
        valid_backends = ("gemini", "google_tts", "supertonic", "aws_polly")
        valid_modes = ("script", "verbatim")
        if backend not in valid_backends:
            raise ValueError(f"Unknown speech backend '{backend}'. Valid values: {', '.join(valid_backends)}.")
        if mode not in valid_modes:
            raise ValueError(f"Unknown speech mode '{mode}'. Valid values: {', '.join(valid_modes)}.")
        return backend, mode

    @staticmethod
    def _to_speakable(text: str, *, strip_speaker_labels: bool = False) -> str:
        """Normalise markdown text and optionally remove leading speaker labels.

        Args:
            text: Markdown or plain text to prepare for synthesis.
            strip_speaker_labels: Whether to remove the text preceding the
                first colon on each non-empty line.

        Returns:
            Text safe to pass to a single-speaker synthesizer.
        """
        plain_text = markdown_to_plain(text)
        if not strip_speaker_labels:
            return plain_text
        return "\n".join(line.partition(":")[2].lstrip() if ":" in line else line for line in plain_text.splitlines())

    async def _synthesize_with_backend(self, text: str, backend: str, output_directory: Path) -> Path:
        """Synthesize text through the optional integrations TTS layer.

        Args:
            text: Already-normalised text to synthesize.
            backend: Valid non-Gemini speech backend selector.
            output_directory: Directory for the generated audio file.

        Returns:
            Path to the backend-native audio file.

        Raises:
            ImportError: If the required optional integrations extra is absent.
        """
        tts_backend = _SPEECH_TO_TTS_BACKEND[backend]
        try:
            from parrot.voice.tts.models import TTSConfig
            from parrot.voice.tts.synthesizer import get_shared_synthesizer
        except ImportError as exc:
            extra = (
                "voice-supertonic"
                if backend == "supertonic"
                else "voice-polly" if backend == "aws_polly" else "voice-tts"
            )
            raise ImportError(f"Install ai-parrot-integrations[{extra}] to use speech backend '{backend}'.") from exc

        config_values = dict(self.speech_tts_options)
        config_values.update(
            {
                "backend": tts_backend,
                "voice": self.speech_voice,
                "language": self.speech_language,
                "mime_format": self.speech_format or _NATIVE_MIME[tts_backend],
            }
        )
        synthesizer = await get_shared_synthesizer(TTSConfig(**config_values))
        result = await synthesizer.synthesize(text, language=self.speech_language)
        extension = _MIME_EXT.get(result.mime_format)
        if extension is None:
            raise ValueError(f"Unsupported TTS MIME format: {result.mime_format}")
        await asyncio.to_thread(output_directory.mkdir, parents=True, exist_ok=True)
        podcast_path = output_directory.joinpath(self._create_filename(prefix="podcast", extension=extension))
        async with aiofiles.open(podcast_path, "wb") as podcast_file:
            await podcast_file.write(result.audio)
        return podcast_path

    async def speech_report(
        self,
        report: str,
        max_lines: int = 15,
        num_speakers: int = 2,
        podcast_instructions: Optional[str] = "for_podcast.txt",
        directory: Optional[Path] = None,
        output_directory: Optional[Path] = None,
        script_model: Optional[str] = None,
        tts_model: Optional[str] = None,
        tts_backend: Optional[SpeechBackend] = None,
        speech_mode: Optional[SpeechMode] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Generate a Transcript Report and a Podcast based on findings."""
        backend, mode = self._resolve_speech_route(tts_backend, speech_mode)
        if backend != "gemini" or mode != "script":
            if directory:
                script_output_directory = directory
            else:
                script_output_directory = STATIC_DIR.joinpath(self.agent_id, "generated_scripts")
            await asyncio.to_thread(script_output_directory.mkdir, parents=True, exist_ok=True)
            script_output_path = script_output_directory.joinpath(
                self._create_filename(prefix="script", extension="txt")
            )

            if mode == "verbatim":
                speakable_text = self._to_speakable(report)
            else:
                if not self.speakers:
                    raise ValueError(
                        f"{type(self).__name__}.speakers is empty; script mode needs at least "
                        "one speaker definition to pick a narrator. Set `speakers` on the "
                        "agent class or use speech_mode='verbatim'."
                    )
                speaker_data = dict(next(iter(self.speakers.values())))
                speaker_data["gender"] = speaker_data.get("gender", "neutral").lower()
                narrator = FictionalSpeaker(**speaker_data)
                narration_instruction = (
                    podcast_instructions
                    if podcast_instructions != "for_podcast.txt"
                    else "Narrate the following report as a single presenter, clearly and concisely, "
                    "highlighting the key findings."
                )
                script_config = ConversationalScriptConfig(
                    context=self.speech_context,
                    speakers=[narrator],
                    report_text=report,
                    system_prompt=self.speech_system_prompt,
                    length=self.speech_length,
                    system_instruction=narration_instruction,
                )
                async with self.client as client:
                    script_kwargs = {
                        "report_data": script_config,
                        "max_lines": max_lines,
                        "use_structured_output": True,
                    }
                    if script_model is not None:
                        script_kwargs["model"] = script_model
                    response = await client.create_conversation_script(**script_kwargs)
                speakable_text = self._to_speakable(response.output.prompt, strip_speaker_labels=True)

            async with aiofiles.open(script_output_path, "w") as script_file:
                await script_file.write(speakable_text)
            self.logger.info(f"Script saved to {script_output_path}")

            if output_directory is None:
                output_directory = STATIC_DIR.joinpath(self.agent_id, "podcasts")
            if backend == "gemini":
                prompt_kwargs = {
                    "prompt": speakable_text,
                    "speakers": [SpeakerConfig(name="Narrator", voice=self.speech_voice or "Charon")],
                }
                if self.speech_language is not None:
                    prompt_kwargs["language"] = self.speech_language
                voice_prompt = SpeechGenerationPrompt(**prompt_kwargs)
                await asyncio.to_thread(output_directory.mkdir, parents=True, exist_ok=True)
                async with self.client as client:
                    speech_kwargs = {"prompt_data": voice_prompt, "output_directory": output_directory}
                    if tts_model is not None:
                        speech_kwargs["model"] = tts_model
                    speech_result = await client.generate_speech(**speech_kwargs)
                return {
                    "script_path": script_output_path,
                    "podcast_path": speech_result.files[0] if speech_result.files else None,
                }

            podcast_path = await self._synthesize_with_backend(speakable_text, backend, output_directory)
            return {"script_path": script_output_path, "podcast_path": podcast_path}

        if directory:
            script_output_directory = directory
        else:
            script_output_directory = STATIC_DIR.joinpath(self.agent_id, "generated_scripts")
        script_output_directory.mkdir(parents=True, exist_ok=True)
        script_name = self._create_filename(prefix="script", extension="txt")
        # creation of speakers: exactly the first `num_speakers` of the agent's
        # speakers. Copy each definition — `self.speakers` is a class-level dict
        # shared by every instance, so it must never be mutated here.
        if num_speakers < 1:
            raise ValueError(f"num_speakers must be >= 1 (got {num_speakers}).")
        if not self.speakers:
            raise ValueError(
                f"{type(self).__name__}.speakers is empty; script mode needs at least "
                "one speaker definition. Set `speakers` on the agent class or use "
                "speech_mode='verbatim'."
            )
        definitions = list(self.speakers.values())
        if len(definitions) > num_speakers:
            self.logger.warning(f"Too many speakers defined, limiting to {num_speakers}.")
        speakers = [
            FictionalSpeaker(**{**speaker, "gender": speaker.get("gender", "neutral").lower()})
            for speaker in definitions[:num_speakers]
        ]

        # 1. Define the script configuration
        # Check if podcast_instructions is content or filename
        if podcast_instructions and ("\n" in podcast_instructions or len(podcast_instructions) > 100):
            # It's likely content (has newlines or is long), use it directly
            podcast_instruction = podcast_instructions
        else:
            # It's a filename, load it — fall back to generic instruction if missing
            podcast_instruction = await self.open_prompt(podcast_instructions or "for_podcast.txt")
            if not podcast_instruction:
                podcast_instruction = (
                    "Create an engaging podcast conversation about the following report. "
                    "The speakers should discuss the key findings naturally, "
                    "ask clarifying questions, and highlight the most important insights."
                )

        # Format the instruction with report text if it has placeholders
        if podcast_instruction and "{report_text}" in podcast_instruction:
            podcast_instruction = podcast_instruction.format(report_text=report)
        script_config = ConversationalScriptConfig(
            context=self.speech_context,
            speakers=speakers,
            report_text=report,
            system_prompt=self.speech_system_prompt,
            length=self.speech_length,  # Use the speech_length attribute
            system_instruction=podcast_instruction or None,
        )
        async with self.client as client:
            # 2. Generate the conversational script
            script_kwargs = {
                "report_data": script_config,
                "max_lines": max_lines,  # Limit to 15 lines for brevity,
                "use_structured_output": True,  # Use structured output for TTS
            }
            if script_model is not None:
                script_kwargs["model"] = script_model
            response = await client.create_conversation_script(**script_kwargs)
            voice_prompt = response.output
            # 3. Save the script to a File:
            script_output_path = script_output_directory.joinpath(script_name)
            async with aiofiles.open(script_output_path, "w") as script_file:
                await script_file.write(voice_prompt.prompt)
            self.logger.info(f"Script saved to {script_output_path}")
        # 4. Generate the audio podcast
        if output_directory is None:
            output_directory = STATIC_DIR.joinpath(self.agent_id, "podcasts")
        output_directory.mkdir(parents=True, exist_ok=True)
        async with self.client as client:
            speech_kwargs = {
                "prompt_data": voice_prompt,
                "output_directory": output_directory,
            }
            if tts_model is not None:
                speech_kwargs["model"] = tts_model
            speech_result = await client.generate_speech(**speech_kwargs)
            if speech_result and speech_result.files:
                self.logger.info(f"Multi-voice speech saved to: {speech_result.files[0]}")
            # 5 Return the script and audio file paths
            return {
                "script_path": script_output_path,
                "podcast_path": speech_result.files[0] if speech_result.files else None,
            }

    async def report(self, prompt_file: str, **kwargs) -> AgentResponse:
        """Generate a report based on the provided prompt."""
        query = await self.open_prompt(prompt_file)
        question = query.format(**kwargs)
        try:
            response = await self.conversation(question=question, max_tokens=8192)
            if isinstance(response, Exception):
                raise response
        except Exception as e:
            print(f"Error invoking agent: {e}")
            raise RuntimeError(f"Failed to generate report due to an error in the agent invocation: {e}") from e
        # Prepare the response object:
        final_report = response.output.strip()
        for key, value in kwargs.items():
            if hasattr(response, key):
                setattr(response, key, value)
        response = self._agent_response(
            user_id=str(kwargs.get("user_id", 1)),
            agent_name=self.name,
            attributes=kwargs.pop("attributes", {}),
            data=final_report,
            status="success",
            created_at=datetime.now(),
            output=response.output,
            response=response,
            **kwargs,
        )
        return await self._generate_report(response)

    async def _generate_report(self, response: AgentResponse, with_speech: bool = True) -> AgentResponse:
        """Generate a report from the response data."""
        final_report = response.output.strip()
        if not final_report:
            response.output = "No report generated."
            response.status = "error"
            return response
        response.transcript = final_report
        try:
            _path = await self.save_transcript(
                transcript=final_report,
            )
            response.add_document(_path)
        except Exception as e:
            self.logger.error(f"Error generating transcript: {e}")
        # generate the PDF file:
        try:
            pdf_output = await self.pdf_report(content=final_report)
            response.set_pdf_path(pdf_output.result.get("file_path", None))
        except Exception as e:
            self.logger.error(f"Error generating PDF: {e}")
        # generate the podcast file:
        if with_speech:
            try:
                podcast_output = await self.speech_report(
                    report=final_report, max_lines=self.speech_length, num_speakers=self.num_speakers
                )
                response.podcast_path = str(podcast_output.get("podcast_path", None))
                response.script_path = str(podcast_output.get("script_path", None))
                response.set_podcast_path(podcast_output.get("podcast_path", None))
            except Exception as e:
                self.logger.error(f"Error generating podcast: {e}")
        # Save the final report to the response
        response.output = textwrap.fill(final_report, width=80)
        response.status = "success"
        return response

    async def generate_presentation(
        self,
        content: str,
        filename_prefix: str = "report",
        template_name: Optional[str] = None,
        pptx_template: str = "corporate_template.pptx",
        output_dir: Optional[Path] = None,
        title: str = None,
        **kwargs,
    ):
        """Generate a PowerPoint presentation using the provided tool."""
        from parrot_tools.powerpoint import PowerPointTool

        if not output_dir:
            output_dir = STATIC_DIR.joinpath(self.agent_id, "documents")
        tool = PowerPointTool(templates_dir=BASE_DIR.joinpath("templates"), output_dir=output_dir)
        return await tool.execute(
            content=content,
            template_name=None,  # Explicitly disable HTML template
            template_vars=None,  # No template variables
            split_by_headings=True,  # Ensure heading-based splitting is enabled
            pptx_template=pptx_template,
            slide_layout=1,
            title_styles={"font_name": "Segoe UI", "font_size": 24, "bold": True, "font_color": "#1f497d"},
            content_styles={"font_name": "Segoe UI", "font_size": 14, "alignment": "left", "font_color": "#333333"},
            max_slides=20,
            file_prefix=filename_prefix,
        )

    async def create_speech(
        self, content: str, language: str = "en-US", only_script: bool = False, **kwargs
    ) -> Dict[str, Any]:
        """Generate a Transcript Report and a Podcast based on findings."""
        output_directory = STATIC_DIR.joinpath(self.agent_id, "documents")
        output_directory.mkdir(parents=True, exist_ok=True)
        script_name = self._create_filename(prefix="script", extension="txt")
        podcast_name = self._create_filename(prefix="podcast", extension="wav")
        try:
            async with self.client as client:
                # 1. Generate the conversational script and podcast:
                return await client.create_speech(
                    content=content,
                    output_directory=output_directory,
                    only_script=only_script,
                    script_file=script_name,
                    podcast_file=podcast_name,
                    language=language,
                )
        except Exception as e:
            self.logger.error(f"Error generating speech: {e}")
            raise RuntimeError(f"Failed to generate speech: {e}") from e

    # =================================================================
    # MCP Server Management Methods
    # =================================================================

    async def add_mcp_server(self, config: MCPServerConfig) -> List[str]:
        """
        Add an MCP server and register its tools.

        Args:
            config: MCPServerConfig with connection details

        Returns:
            List of registered tool names

        Example:
            >>> config = MCPServerConfig(
            ...     name="weather_api",
            ...     url="https://api.example.com/mcp",
            ...     auth_type="api_key",
            ...     auth_config={"api_key": "xxx"}
            ... )
            >>> tools = await agent.add_mcp_server(config)
        """
        try:
            return await self.tool_manager.add_mcp_server(config)
        except Exception as exc:  # pragma: no cover - defensive
            self.logger.error("Failed to add MCP server %s: %s", getattr(config, "name", "unknown"), exc, exc_info=True)
            return []

    async def setup_mcp_servers(self, configurations: Optional[List[MCPServerConfig]] = None) -> None:
        """
        Add several MCP servers at once.

        Called by the agent registry with the ``mcp_servers`` section of an
        agent definition. A server that fails to register is logged and
        skipped; the remaining servers are still added.

        Args:
            configurations: List of MCPServerConfig objects (``None`` is a no-op).
        """
        for config in configurations or []:
            try:
                tools = await self.add_mcp_server(config)
                self.logger.info("Added MCP server '%s' with tools: %s", getattr(config, "name", "unknown"), tools)
            except Exception as exc:
                self.logger.error(
                    "Failed to add MCP server '%s': %s", getattr(config, "name", "unknown"), exc, exc_info=True
                )

    async def add_mcp_server_url(
        self,
        name: str,
        url: str,
        auth_type: Optional[str] = None,
        auth_config: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        allowed_tools: Optional[List[str]] = None,
        blocked_tools: Optional[List[str]] = None,
        **kwargs,
    ) -> List[str]:
        """
        Convenience method to add a public URL-based MCP server.

        This is a simplified interface for adding HTTP MCP servers
        without manually creating MCPServerConfig objects.

        Args:
            name: Unique name for the MCP server
            url: Base URL of the MCP server
            auth_type: Optional authentication type ('api_key', 'bearer', 'oauth', 'basic')
            auth_config: Authentication configuration dict
            headers: Additional HTTP headers
            allowed_tools: Whitelist of tool names to register
            blocked_tools: Blacklist of tool names to skip
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names

        Examples:
            >>> # Public server with no auth
            >>> tools = await agent.add_mcp_server_url(
            ...     "public_api",
            ...     "https://api.example.com/mcp"
            ... )

            >>> # API key authenticated server
            >>> tools = await agent.add_mcp_server_url(
            ...     "weather",
            ...     "https://weather.example.com/mcp",
            ...     auth_type="api_key",
            ...     auth_config={"api_key": "your-key-here"}
            ... )

            >>> # Server with custom headers and tool filtering
            >>> tools = await agent.add_mcp_server_url(
            ...     "finance",
            ...     "https://finance.example.com/mcp",
            ...     headers={"User-Agent": "AI-Parrot/1.0"},
            ...     allowed_tools=["get_stock_price", "get_market_data"]
            ... )
        """
        config = create_http_mcp_server(
            name=name, url=url, auth_type=auth_type, auth_config=auth_config, headers=headers, **kwargs
        )

        # Apply tool filtering if specified
        if allowed_tools:
            config.allowed_tools = allowed_tools
        if blocked_tools:
            config.blocked_tools = blocked_tools

        return await self.add_mcp_server(config)

    async def add_local_mcp_server(
        self, name: str, script_path: Union[str, Path], interpreter: str = "python", **kwargs
    ) -> List[str]:
        """
        Add a local stdio MCP server.

        Args:
            name: Unique name for the MCP server
            script_path: Path to the MCP server script
            interpreter: Interpreter to use (default: "python")
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names

        Example:
            >>> tools = await agent.add_local_mcp_server(
            ...     "local_tools",
            ...     "/path/to/mcp_server.py"
            ... )
        """
        config = create_local_mcp_server(name, script_path, interpreter, **kwargs)
        return await self.add_mcp_server(config)

    async def add_http_mcp_server(
        self,
        name: str,
        url: str,
        auth_type: Optional[str] = None,
        auth_config: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> List[str]:
        """
        Add an HTTP MCP server with optional authentication.

        This is an alias for add_mcp_server_url for backward compatibility.

        Args:
            name: Unique name for the MCP server
            url: Base URL of the MCP server
            auth_type: Optional authentication type
            auth_config: Authentication configuration
            headers: Additional HTTP headers
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names
        """
        config = create_http_mcp_server(name, url, auth_type, auth_config, headers, **kwargs)
        return await self.add_mcp_server(config)

    async def add_api_key_mcp_server(
        self,
        name: str,
        url: str,
        api_key: str,
        header_name: str = "X-API-Key",
        use_bearer_prefix: bool = False,
        **kwargs,
    ) -> List[str]:
        """
        Add an API-key authenticated MCP server.

        Args:
            name: Unique name for the MCP server
            url: Base URL of the MCP server
            api_key: API key for authentication
            header_name: Header name for the API key (default: "X-API-Key")
            use_bearer_prefix: If True, prepend "Bearer " to the API key value (default: False)
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names

        Example:
            >>> tools = await agent.add_api_key_mcp_server(
            ...     "weather_api",
            ...     "https://api.weather.com/mcp",
            ...     api_key="your-api-key",
            ...     header_name="Authorization"
            ... )

            >>> # For Bearer token format (e.g., Fireflies API)
            >>> tools = await agent.add_api_key_mcp_server(
            ...     "fireflies",
            ...     "https://api.fireflies.ai/mcp",
            ...     api_key="your-api-key",
            ...     header_name="Authorization",
            ...     use_bearer_prefix=True
            ... )
        """
        config = create_api_key_mcp_server(
            name=name, url=url, api_key=api_key, header_name=header_name, use_bearer_prefix=use_bearer_prefix, **kwargs
        )
        return await self.add_mcp_server(config)

    async def remove_mcp_server(self, server_name: str):
        """
        Remove an MCP server and unregister its tools.

        Args:
            server_name: Name of the MCP server to remove
        """
        await self.tool_manager.remove_mcp_server(server_name)
        self.logger.info(f"Removed MCP server: {server_name}")

    def list_mcp_servers(self) -> List[str]:
        """
        List all connected MCP servers.

        Returns:
            List of MCP server names
        """
        return self.tool_manager.list_mcp_servers()

    def get_mcp_client(self, server_name: str):
        """
        Get the MCP client for a specific server.

        Args:
            server_name: Name of the MCP server

        Returns:
            MCPClient instance or None
        """
        return self.tool_manager.get_mcp_client(server_name)

    async def shutdown(self, **kwargs):
        """
        Shutdown the agent and disconnect all MCP servers.
        """
        if hasattr(self, "tool_manager"):
            await self.tool_manager.disconnect_all_mcp()
            self.logger.info("Disconnected all MCP servers")

        # FEAT-538: stop scheduling and close only what the runtime owns.
        # Shielded because shutdown is frequently reached via cancellation,
        # and a cancelled stop would leave the retention loop running and
        # the pool open — the exact leak this call exists to prevent.
        runtime = getattr(self, "task_memory_runtime", None)
        if runtime is not None and getattr(runtime, "is_running", False):
            try:
                await asyncio.shield(runtime.stop())
            except asyncio.CancelledError:
                self.logger.warning("Task-memory shutdown was cancelled; the runtime stop was shielded")
                raise
            except Exception:  # noqa: BLE001 - shutdown must not mask the original failure
                self.logger.warning("Task-memory runtime did not stop cleanly", exc_info=True)

        if hasattr(super(), "shutdown"):
            await super().shutdown(**kwargs)

    def as_tool(
        self,
        tool_name: str = None,
        tool_description: str = None,
        use_conversation_method: bool = True,
        context_filter: Optional[Callable[[AgentContext], AgentContext]] = None,
    ) -> "AgentTool":
        """
        Convert this agent into an AgentTool that can be used by other agents.

        This allows agents to be composed and used as tools in orchestration scenarios.

        Args:
            tool_name: Custom name for the tool (defaults to agent name)
            tool_description: Description of what this agent does
            use_conversation_method: Whether to use conversation() or invoke()
            context_filter: Optional function to filter context before execution
            question_description: Custom description for the query parameter
            context_description: Custom description for the context parameter

        Returns:
            AgentTool: Tool wrapper for this agent

        Example:
            >>> hr_agent = BasicAgent(name="HRAgent", ...)
            >>> hr_tool = hr_agent.as_tool(
            ...     tool_description="Handles HR policy questions"
            ... )
            >>> orchestrator.tool_manager.add_tool(hr_tool)
        """
        # Default descriptions based on agent properties
        default_description = f"Specialized agent: {self.name}. " f"Role: {self.role}. " f"Goal: {self.goal}."

        return AgentTool(
            agent=self,
            tool_name=tool_name,
            tool_description=tool_description or default_description,
            use_conversation_method=use_conversation_method,
            context_filter=context_filter,
        )

    def register_as_tool(
        self, target_agent: "BasicAgent", tool_name: str = None, tool_description: str = None, **kwargs
    ) -> None:
        """
        Register this agent as a tool in another agent's tool manager.

        This is a convenience method that combines as_tool() and registration.

        Args:
            target_agent: The agent to register this tool with
            tool_name: Custom name for the tool
            tool_description: Description of what this agent does
            **kwargs: Additional arguments for as_tool()

        Example:
            >>> hr_agent = BasicAgent(name="HRAgent", ...)
            >>> employee_agent = BasicAgent(name="EmployeeAgent", ...)
            >>> orchestrator = OrchestratorAgent(name="Orchestrator")
            >>>
            >>> hr_agent.register_as_tool(
            ...     orchestrator,
            ...     tool_description="Handles HR policies and procedures"
            ... )
            >>> employee_agent.register_as_tool(
            ...     orchestrator,
            ...     tool_description="Manages employee data"
            ... )
        """
        agent_tool = self.as_tool(tool_name=tool_name, tool_description=tool_description, **kwargs)

        # Register in bot's tool manager
        target_agent.tool_manager.add_tool(agent_tool)

        # CRITICAL: Sync tools to LLM after registration
        if hasattr(target_agent, "sync_tools"):
            target_agent.sync_tools()

        self.logger.info(
            f"Registered {self.name} as tool '{agent_tool.name}' " f"in {target_agent.name}'s tool manager"
        )

    def add_dataframe(self, df, name: str = None):
        """
        Add a dataframe to the agent and configure PythonPandasTool.

        Args:
            df: pandas DataFrame to add
            name: Optional name for the dataframe. If None, uses df{index}
        """
        if not isinstance(df, pd.DataFrame):
            raise ValueError("Input must be a pandas DataFrame")

        # Generate name if not provided
        if name is None:
            name = f"df{len(self.dataframes)}"

        # Store dataframe
        self.dataframes[name] = df

        # Clear cache to regenerate dataframe info
        self._dataframe_info_cache = None

        # Add or update PythonPandasTool
        self._configure_pandas_tool()

        # Update system prompt
        self._update_system_prompt_with_dataframes()

        return self

    def _configure_pandas_tool(self):
        """Add or reconfigure PythonPandasTool with current dataframes."""
        # Check if tool already exists
        pandas_tool = next(
            (tool for tool in self.tools if isinstance(tool, PythonPandasTool)),
            None,
        )

        if pandas_tool is None:
            # Create new PythonPandasTool
            pandas_tool = PythonPandasTool(dataframes=self.dataframes)
            self.tool_manager.add_tool(pandas_tool)
        else:
            # Update existing tool with new dataframes
            pandas_tool.dataframes = self.dataframes

    def _generate_dataframe_info(self) -> str:
        """Generate dataframe information for system prompt."""
        if not self.dataframes:
            return ""

        if self._dataframe_info_cache is not None:
            return self._dataframe_info_cache

        info_parts = ["# Available DataFrames\n"]

        for name, df in self.dataframes.items():
            info_parts.extend(
                (
                    f"\n## DataFrame: `{name}`",
                    f"- Shape: {df.shape[0]} rows × {df.shape[1]} columns",
                    f"- Columns: {', '.join(df.columns.tolist())}",
                    "- Column Types:",
                )
            )
            info_parts.extend(f"  - {col}: {dtype}" for col, dtype in df.dtypes.items())

            # Add sample statistics for numeric columns
            numeric_cols = df.select_dtypes(include=["number"]).columns
            if len(numeric_cols) > 0:
                info_parts.append("- Summary Statistics (numeric columns):")
                info_parts.extend(
                    f"  - {col}: min={df[col].min():.2f}, max={df[col].max():.2f}, mean={df[col].mean():.2f}"
                    for col in numeric_cols[:5]
                )
            # Add sample rows
            info_parts.append(f"- Sample (first 3 rows):\n{df.head(3).to_string()}")

        info_parts.append("\nUse PythonPandasTool to query and analyze these dataframes.")

        self._dataframe_info_cache = "\n".join(info_parts)
        return self._dataframe_info_cache

    def _update_system_prompt_with_dataframes(self):
        """Inject dataframe information into system prompt.

        When PromptBuilder is active, adds a DATAFRAME_CONTEXT_LAYER so the
        information flows through the composable layer system. Falls back to
        legacy template manipulation otherwise.
        """
        df_info = self._generate_dataframe_info()

        if not df_info:
            return

        if self._prompt_builder is not None:
            from .prompts.domain_layers import DATAFRAME_CONTEXT_LAYER

            self._prompt_builder.add(DATAFRAME_CONTEXT_LAYER)
            self._dataframe_schemas = df_info
            return

        # Legacy path: inject into system_prompt_template
        if "$pre_context" in self.system_prompt_template:
            marker = "$pre_context"
        elif "$context" in self.system_prompt_template:
            marker = "$context"
        else:
            self.system_prompt_template += f"\n\n{df_info}"
            return

        parts = self.system_prompt_template.split(marker, 1)
        self.system_prompt_template = f"{parts[0]}{df_info}\n\n{marker}{parts[1]}"

    async def create_system_prompt(self, **kwargs):
        if self._prompt_builder and hasattr(self, "_dataframe_schemas"):
            if "dataframe_schemas" not in kwargs and self._dataframe_schemas:
                kwargs["dataframe_schemas"] = self._dataframe_schemas
        return await super().create_system_prompt(**kwargs)

    def remove_dataframe(self, name: str):
        """Remove a dataframe by name."""
        if name in self.dataframes:
            del self.dataframes[name]
            self._dataframe_info_cache = None
            self._configure_pandas_tool()
            self._update_system_prompt_with_dataframes()

    async def followup(
        self,
        question: str,
        turn_id: str,
        data: Any,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        use_conversation_history: bool = True,
        memory: Optional[Any] = None,
        ctx: Optional[Any] = None,
        structured_output: Optional[Any] = None,
        output_mode: Any = None,
        format_kwargs: dict = None,
        return_structured: bool = True,
        **kwargs,
    ) -> AIMessage:
        """Generate a follow-up question using a previous turn as context."""
        if not turn_id:
            raise ValueError("turn_id is required for follow-up questions")

        session_id = session_id or str(uuid.uuid4())
        user_id = user_id or "anonymous"

        previous_interaction = await self.answer_memory.get(turn_id)
        if not previous_interaction:
            raise ValueError(f"No conversation turn found for turn_id {turn_id}")

        if isinstance(data, str):
            context_str = data
        else:
            try:
                import json

                context_str = json.dumps(data, indent=2, default=str)
            except Exception:
                context_str = str(data)
        from string import Template

        followup_prompt = Template(
            "Based on the previous question "
            "$prev_question and answer $prev_answer "
            "and using this data as context $context, "
            "you need to answer this question:\n"
            "$question"
        ).safe_substitute(
            prev_question=previous_interaction["question"],
            prev_answer=previous_interaction["answer"],
            context=context_str,
            question=question,
        )

        return await self.ask(
            question=followup_prompt,
            session_id=session_id,
            user_id=user_id,
            use_conversation_history=use_conversation_history,
            memory=memory,
            ctx=ctx,
            structured_output=structured_output,
            output_mode=output_mode,
            format_kwargs=format_kwargs,
            return_structured=return_structured,
            **kwargs,
        )


class Agent(BasicAgent):
    """A general-purpose agent with no additional tools."""

    def agent_tools(self) -> List[AbstractTool]:
        """Return the agent-specific tools."""
        return []
