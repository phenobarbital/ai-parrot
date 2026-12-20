"""
PythonREPLTool migrated to use AbstractTool framework.
"""

from typing import (
    TYPE_CHECKING,
    AsyncContextManager,
    AsyncIterator,
    Callable,
    Literal,
    Optional,
    Dict,
    Any,
    List,
    Union,
)
import ast
import asyncio
import os
import types
import re
import sys
import contextlib
import uuid
from concurrent.futures import ThreadPoolExecutor

from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import pandas as pd
import numpy as np

from pydantic import BaseModel, Field
from datamodel.parsers.json import json_decoder, json_encoder  # noqa  pylint: disable=E0611
from navconfig import BASE_DIR, config
from parrot._imports import lazy_import
from parrot.security.redaction import redact_text
from .abstract import AbstractTool

if TYPE_CHECKING:
    from .repl_worker.handle import WorkerHandle
    from .repl_worker.inprocess import InProcessHandle
    from .repl_worker.pool import WorkerPool
    from .repl_worker.protocol import WorkerConfig


class _ReplLeaseUncertain(Exception):
    """Handed to a session lease's exit so the registry retires the worker."""


def brace_escape(text: str) -> str:
    """Escape curly braces in text for format strings."""
    return text.replace("{", "{{").replace("}", "}}")


def sanitize_input(query: str) -> str:
    """
    Sanitize input to the python REPL.
    Remove whitespace, backtick & python (if llm mistakes python console as terminal)

    Args:
        query: The query to sanitize

    Returns:
        The sanitized query
    """
    query = query.strip()

    # Handle code blocks
    if query.startswith("```python"):
        query = query[9:]
    elif query.startswith("```"):
        query = query[3:]

    if query.endswith("```"):
        query = query[:-3]

    # Clean up any remaining leading/trailing whitespace
    query = query.strip()

    # Handle common formatting issues
    lines = query.split("\n")
    # Remove empty lines at start and end
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()

    return "\n".join(lines)


class PythonREPLArgs(BaseModel):
    """Arguments schema for PythonREPLTool."""

    code: str = Field(description="Python code to execute in the REPL environment")
    debug: bool = False


#: Accepted values for ``PythonREPLTool(execution_mode=...)`` /
#: ``PYTHON_REPL_EXECUTION_MODE``.
_EXECUTION_MODES = ("worker", "inprocess")


def resolve_execution_mode(explicit: Optional[str] = None) -> str:
    """Resolve the REPL execution mode: explicit argument, else environment.

    Args:
        explicit: The ``execution_mode`` constructor argument. ``None`` reads
            ``PYTHON_REPL_EXECUTION_MODE`` from the environment / navconfig
            (fallback ``"worker"``), so a deployment can flip every tool —
            including the ones agents such as ``PandasAgent`` build
            internally — without touching agent code.

    Returns:
        ``"worker"`` (persistent sandboxed worker process, the default) or
        ``"inprocess"`` (pre-FEAT-380 behaviour: code runs inside the host
        process, see ``repl_worker/inprocess.py``).

    Raises:
        ValueError: The value is not one of :data:`_EXECUTION_MODES`.
    """
    raw = explicit if explicit is not None else config.get("PYTHON_REPL_EXECUTION_MODE", fallback="worker")
    mode = str(raw).strip().lower()
    if mode not in _EXECUTION_MODES:
        raise ValueError(
            f"invalid PythonREPLTool execution_mode {raw!r}: expected one of {', '.join(_EXECUTION_MODES)}"
        )
    return mode


def default_worker_config() -> "WorkerConfig":
    """Build the ``WorkerConfig`` of a tool that was not given one, from the deployment settings.

    Reads ``PYTHON_REPL_MAX_WORKERS``, ``PYTHON_REPL_PREWARM_WORKERS`` and
    ``PYTHON_REPL_IDLE_TTL_SECONDS`` (see ``parrot.conf``), so a deployment can
    size the pools of the tools agents such as ``PandasAgent`` build internally.

    Returns:
        The worker configuration; every other limit keeps its default.

    Raises:
        ValueError: A worker count is negative or the idle TTL is not positive.
    """
    from parrot import conf  # noqa: PLC0415
    from parrot.tools.repl_worker.protocol import WorkerConfig  # noqa: PLC0415 - import cycle

    if conf.PYTHON_REPL_MAX_WORKERS < 0 or conf.PYTHON_REPL_PREWARM_WORKERS < 0:
        raise ValueError("PYTHON_REPL_MAX_WORKERS and PYTHON_REPL_PREWARM_WORKERS must be 0 or greater")
    if conf.PYTHON_REPL_IDLE_TTL_SECONDS <= 0:
        raise ValueError("PYTHON_REPL_IDLE_TTL_SECONDS must be positive")
    return WorkerConfig(
        max_workers=conf.PYTHON_REPL_MAX_WORKERS,
        prewarm_pool_size=conf.PYTHON_REPL_PREWARM_WORKERS,
        idle_ttl_seconds=conf.PYTHON_REPL_IDLE_TTL_SECONDS,
    )


class PythonREPLTool(AbstractTool):
    """Python REPL Tool with pre-loaded data science libraries and enhanced capabilities.

    Features:
    - Pre-loaded libraries: pandas (pd), numpy (np), numexpr (ne)
    - Lazy-loaded optional libraries: altair, plotly, folium
    - Report directory management
    - JSON serialization/deserialization for execution results

    matplotlib and seaborn are NOT available (FEAT-423) — visualization flows
    through structured-chart / A2UI output modes, with altair as the sole
    fallback for complex edge cases. ``matplotlib``/``matplotlib.pyplot`` are
    in ``BLOCKED_IMPORTS``.
    """

    name = "python_repl"
    description = (
        "Execute Python code with pre-loaded data science libraries (pandas, numpy, altair, plotly). "
        "To save a chart use export_chart(chart, 'name.html'); .save() is blocked."
    )
    args_schema = PythonREPLArgs

    # Class variable to track if environment has been bootstrapped
    _bootstrapped = False

    # Libraries blocked from import via python_repl.
    BLOCKED_IMPORTS: set = {
        "builtins",
        "ctypes",
        "ftplib",
        "glob",
        "http",
        "importlib",
        "inspect",
        "matplotlib",
        "matplotlib.pyplot",
        "os",
        "pathlib",
        "pickle",
        "requests",
        "shutil",
        "socket",
        "ssl",
        "subprocess",
        "sys",
        "tempfile",
        "urllib",
    }
    BLOCKED_NAMES: set = {
        "__builtins__",
        "__debug__",
        "__import__",
        "breakpoint",
        "compile",
        "delattr",
        "eval",
        "exec",
        "getattr",
        "globals",
        "hasattr",
        "input",
        "locals",
        "open",
        "setattr",
        "vars",
    }
    # NOTE: attribute blocking is name-based (no type info), so names that
    # collide with core pandas / builtin idioms must NOT be listed here.
    # ``rename`` / ``replace`` / ``remove`` were meant for os/pathlib file ops,
    # but those modules are categorically un-importable in the sandbox anyway,
    # while df.rename(), df.replace(), str.replace() and list.remove() are
    # everyday data-analysis calls.
    BLOCKED_ATTRIBUTES: set = {
        "__class__",
        "__dict__",
        "__globals__",
        "__mro__",
        "__subclasses__",
        "absolute",
        "chmod",
        "chown",
        "connect",
        "cwd",
        "environ",
        "expanduser",
        "glob",
        "home",
        "iterdir",
        "mkdir",
        "modules",
        "open",
        "popen",
        "read_bytes",
        "read_text",
        "request",
        "resolve",
        "rglob",
        "rmdir",
        "socket",
        "system",
        "unlink",
        "urlopen",
        "walk",
        "write_bytes",
        "write_text",
    }

    def __init__(
        self,
        locals_dict: Optional[Dict] = None,
        globals_dict: Optional[Dict] = None,
        report_dir: Optional[Path] = None,
        setup_code: Optional[str] = None,
        sanitize_input_enabled: bool = True,
        debug: bool = False,
        policy=None,  # FEAT-252 (TASK-1614): PythonExecutionPolicy | None
        executor_max_workers: Optional[int] = None,
        worker_config=None,  # FEAT-380 Module 5: repl_worker.protocol.WorkerConfig | None
        execution_mode: Optional[str] = None,
        **kwargs,
    ):
        """
        Initialize the Python REPL tool.

        Args:
            locals_dict: Local variables for the REPL
            globals_dict: Global variables for the REPL
            report_dir: Directory for saving reports
            setup_code: Custom setup code to run
            sanitize_input_enabled: Whether to sanitize input
            policy: ``PythonExecutionPolicy`` for the allowlist-first AST gate.
                Defaults to ``general_profile()``.
            executor_max_workers: Size of the dedicated thread pool used to run
                (``None`` auto-sizes it to the ``WorkerPool`` capacity:
                ``_effective_ceiling(cfg) + cfg.prewarm_pool_size`` with
                ``cfg = worker_config or default_worker_config()``; an explicit int is used as-is)
                generated code (FEAT-380 Module 1 / AC1). A runaway loop then
                only exhausts this REPL-scoped pool instead of the framework's
                shared default executor. Kept for the palliative that shipped
                in Module 1; no longer on the code-execution path itself
                (Module 5 moves that to the worker process) but preserved so
                any caller still relying on the attribute keeps working.
            worker_config: ``repl_worker.protocol.WorkerConfig`` — resource
                limits / lifecycle tuning for this instance's persistent
                worker process (FEAT-380 Module 5). Defaults to
                :func:`default_worker_config` (the ``PYTHON_REPL_*`` settings).
            execution_mode: ``"worker"`` (default — persistent sandboxed
                worker process) or ``"inprocess"`` (escape hatch: generated
                code runs inside the host process on ``_repl_executor``, the
                pre-FEAT-380 behaviour, with NO process isolation, rlimits or
                SIGKILL deadline). ``None`` reads the
                ``PYTHON_REPL_EXECUTION_MODE`` environment variable
                (fallback ``"worker"``). See ``repl_worker/inprocess.py``.
            **kwargs: Additional arguments for AbstractTool
        """
        # Check Python version
        if sys.version_info < (3, 9):
            raise ValueError("This tool requires Python 3.9 or higher " f"(you have Python version: {sys.version})")

        # Set default output directory for reports
        if not report_dir:
            report_dir = BASE_DIR.joinpath("static", "reports")

        # Initialize parent class
        super().__init__(output_dir=report_dir, **kwargs)

        # FEAT-252 (TASK-1614): allowlist-first AST gate
        from parrot.security.python_sanitizer import PythonCodeSanitizer, general_profile

        _policy = policy if policy is not None else general_profile()
        self._code_sanitizer = PythonCodeSanitizer(_policy)

        # Configuration
        self.sanitize_input_enabled = sanitize_input_enabled
        self.setup_code = setup_code or self._get_default_setup_code()

        # Initialize execution environment
        self.locals = locals_dict or {}
        self.globals = globals_dict or {}

        # FEAT-380 Module 1 (AC1): dedicated, bounded executor for generated
        # code — a runaway loop then only hijacks this REPL-scoped pool
        # instead of the framework's shared default ThreadPoolExecutor.
        if worker_config is None:
            worker_config = default_worker_config()
        if executor_max_workers is None:
            # Lazy imports: avoid import cycles with the repl_worker package.
            from parrot.tools.repl_worker import WorkerPool

            executor_max_workers = (
                WorkerPool._effective_ceiling(worker_config) + worker_config.prewarm_pool_size
            )
        self._repl_executor = ThreadPoolExecutor(
            max_workers=executor_max_workers,
            thread_name_prefix="python-repl",
        )
        self.logger.debug(
            "Created dedicated python-repl executor (max_workers=%s)",
            executor_max_workers,
        )

        # FEAT-380 Module 5: this tool instance IS the session (there is no
        # broader session concept today, per the Codebase Contract) — one
        # persistent worker process per instance, acquired lazily on first
        # `_execute()`/namespace-API call, never in `__init__` (spec: lazy
        # start). `_worker_repl_kwargs` mirrors the settings that shape
        # `_execute_code()`'s behaviour on the WORKER's own instance — these
        # must be set at the worker's construction time since it reads them
        # off `self` there, not on the host's instance.
        self._session_id = f"pythonrepl-{uuid.uuid4().hex}"
        self._worker_config = worker_config
        self._worker_pool = None
        #: Exclusive, owner-only output directory of this instance's private worker (set on first acquire).
        self._private_output_dir: Optional[Path] = None
        self._pending_worker_reset = False
        self._worker_repl_kwargs = {
            "setup_code": self.setup_code,
        }
        # Execution mode (escape hatch): explicit arg > PYTHON_REPL_EXECUTION_MODE
        # env var > "worker". Resolved once here so every later
        # `_get_worker_handle()` call branches on a fixed value.
        self._execution_mode = resolve_execution_mode(execution_mode)
        self._inprocess_handle = None
        #: FEAT-1046: lifecycle of this tool's worker resources. Only the
        #: instance built here owns its executor; session clones
        #: (``create_session_clone``) borrow it. ``ReplTurn`` marks its
        #: clone with ``_repl_turn_owned``.
        self._repl_closed = False
        self._owns_repl_executor = True
        self._repl_turn_owned = False
        #: Set by `end_session()` on a turn-owned clone: no more model execution.
        self._retire_requested = False
        if self._execution_mode == "inprocess":
            self.logger.warning(
                "PythonREPLTool %s: execution_mode='inprocess' — generated code runs INSIDE "
                "the host process (no worker sandbox, no rlimits, no SIGKILL deadline). "
                "Use only as a temporary escape hatch; unset PYTHON_REPL_EXECUTION_MODE "
                "to restore the worker-process sandbox.",
                self.name,
            )

        # Setup the environment
        self._setup_environment()

        # Debug:
        self.debug = debug

        # Bootstrap the environment if not already done
        self._bootstrap()

    def _execute_function(self, func, *args, **kwargs):
        """Execute a function with proper error isolation to prevent crashes."""
        try:
            return func(*args, **kwargs)
        except (SystemExit, KeyboardInterrupt):
            # Don't catch KeyboardInterrupt as users should be able to interrupt
            raise
        except Exception as e:
            # Log the error but don't let it crash the system
            self.logger.error(f"Error in {func.__name__}: {e}", exc_info=True)
            return f"Error: {type(e).__name__}: {str(e)}"

    def _default_output_dir(self) -> Path:
        """Get the default output directory for Python REPL outputs."""
        return self.static_dir / "reports" / "python_repl"

    def _setup_environment(self) -> None:
        """Set up the Python environment with libraries and tools."""
        # Security: verify output_dir stays within static_dir to prevent
        # path-traversal (defense-in-depth; also validated by AbstractTool.__init__).
        resolved = self.output_dir.resolve()
        base = self.static_dir.resolve()
        if not (resolved == base or str(resolved).startswith(str(base) + os.sep)):
            raise ValueError(f"output_dir escapes static_dir: {self.output_dir}")
        # Ensure output directory exists
        if not resolved.exists():
            resolved.mkdir(parents=True, exist_ok=True)

        # Core lib (numexpr) lives in [project.dependencies], so a plain
        # import is fine — failure here means the install is broken.
        import numexpr as ne

        # Optional plotting libs are only registered in self.locals when
        # importable. User code that imports a missing lib still gets a
        # normal ImportError; user code referencing the convenience name
        # (e.g. `hv`) gets a clear NameError.
        optional_libs: Dict[str, Any] = {}

        try:
            optional_libs["altair"] = lazy_import("altair", extra="images")
        except ImportError as exc:
            self.logger.debug(str(exc))

        try:
            optional_libs["px"] = lazy_import("plotly.express", package_name="plotly", extra="images")
            optional_libs["go"] = lazy_import("plotly.graph_objects", package_name="plotly", extra="images")
            optional_libs["pio"] = lazy_import("plotly.io", package_name="plotly", extra="images")
        except ImportError as exc:
            self.logger.debug(str(exc))

        try:
            optional_libs["folium"] = lazy_import("folium", extra="agents")
        except ImportError as exc:
            self.logger.debug(str(exc))

        def store_result(key: str, value: Any) -> str:
            """Store a result under ``key`` in the REPL namespace.

            The system prompt has always advertised this function; it now
            actually exists. The stored value becomes a regular namespace
            variable, so DataFrames stored here are resolvable via the
            ``data_variable``/``data_variables`` response fields.
            """
            key = str(key)
            self.locals[key] = value
            self.locals.setdefault("execution_results", {})[key] = value
            desc = type(value).__name__
            if isinstance(value, pd.DataFrame):
                desc += f" shape={value.shape}"
            return f"stored '{key}' ({desc})"

        def list_variables() -> List[Dict[str, Any]]:
            """List user-visible variables in the REPL namespace.

            Safe replacement for ``globals()``/``locals()`` (which the sandbox
            denies): returns name, type and shape info for data variables —
            modules, callables and private names are skipped.
            """
            entries: List[Dict[str, Any]] = []
            for var_name, value in sorted(self.locals.items()):
                if var_name.startswith("_"):
                    continue
                if isinstance(value, types.ModuleType) or callable(value):
                    continue
                entry: Dict[str, Any] = {"name": var_name, "type": type(value).__name__}
                if isinstance(value, pd.DataFrame):
                    entry["shape"] = value.shape
                    entry["columns"] = list(value.columns)[:50]
                elif isinstance(value, pd.Series):
                    entry["shape"] = value.shape
                elif isinstance(value, (list, tuple, set, dict, str)):
                    entry["len"] = len(value)
                entries.append(entry)
            return entries

        # An immutable copy: user code can mutate the Path object it is given.
        export_directory = str(self.output_dir)

        def export_chart(chart: Any, filename: str) -> str:
            """Write ``chart`` as a new HTML file in the report directory.

            The supported way to export a chart: the sanitizer denies every
            ``.save`` attribute (FEAT-1061). ``filename`` must be a bare
            ``.html`` name, and an existing file is never overwritten.

            Args:
                chart: An altair or plotly chart, or a folium map.
                filename: File name only, for example ``"sales.html"``.

            Returns:
                The path of the written file.
            """
            if not isinstance(filename, str):
                raise TypeError("filename must be a str")
            # Exact str copy: a subclass could answer the checks below falsely.
            name = str.__str__(filename)
            if name != os.path.basename(name) or name.startswith(".") or not name.endswith(".html"):
                raise ValueError(f"filename must be a bare '.html' file name, got {name!r}")
            if hasattr(chart, "to_html"):
                html = chart.to_html()
            elif hasattr(chart, "get_root"):
                html = chart.get_root().render()
            else:
                raise TypeError(f"cannot export a {type(chart).__name__} as HTML")
            if not isinstance(html, str):
                raise TypeError("the chart did not render to HTML text")
            # Encode first, so a bad string cannot leave an empty file behind.
            data = str.encode(html, "utf-8")
            target = Path(export_directory) / name
            # "x" creates exclusively: it refuses existing files and symlinks.
            with open(target, "xb") as handle:
                handle.write(data)
            return str(target)

        # Update locals with essential libraries and tools
        self.locals.update(
            {
                # Core data science libraries (always available — in [project.dependencies])
                "pd": pd,
                "np": np,
                "numexpr": ne,
                # JSON utilities
                "json_encoder": json_encoder,
                "json_decoder": json_decoder,
                "extended_json": {
                    "dumps": json_encoder,
                    "loads": json_decoder,
                },
                # Directory and results management
                "report_directory": Path(self.output_dir),
                "execution_results": {},
                "list_variables": list_variables,
                "store_result": store_result,
                "export_chart": export_chart,
                "execute_safely": lambda code: self.execute_code_safely(code),
            }
        )

        # Merge in any optional plotting libs that imported successfully.
        self.locals.update(optional_libs)

        # Mirror locals into globals so user code can see everything
        self.globals.update(self.locals)

        self.logger.info(f"Python REPL environment setup complete. Output dir: {self.output_dir}")

    def _get_default_setup_code(self) -> str:
        """Get the default setup code."""
        return """
# Python REPL Environment Setup
import warnings
warnings.filterwarnings('ignore')

# Ensure essential libraries are imported
try:
    # Uncomment when parrot.bots.tools is available
    # from parrot.bots.tools import (
    #     quick_eda,
    #     generate_eda_report,
    #     list_available_dataframes,
    #     create_plot,
    #     generate_pdf_from_html
    # )
    pass
except ImportError as e:
    print(f"Note: Some parrot tools not available: {e}")

print(f"🐍 Python REPL Environment Ready!")
print(f"📊 Pandas version: {pd.__version__}")
print(f"🔢 NumPy version: {np.__version__}")
print(f"📁 Report directory: {report_directory}")
print("Use 'execution_results' dict to store intermediate results.")
"""

    def _bootstrap(self) -> None:
        """Bootstrap the REPL environment."""
        if PythonREPLTool._bootstrapped:
            return

        self.logger.info("Running REPL bootstrap code...")
        try:
            result = self._execute_code(self.setup_code, enforce_security=False)
            if result.strip():
                self.logger.info(f"Bootstrap output: {result}")
        except Exception as e:
            self.logger.error("Error during REPL bootstrap", exc_info=e)

        PythonREPLTool._bootstrapped = True

    def _check_ast_security(self, tree: ast.AST) -> Optional[str]:
        """Return a policy error when user code tries to access unsafe APIs."""
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in self.BLOCKED_IMPORTS:
                        return f"BlockedOperationError: import '{alias.name}' is blocked " "in python_repl."
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                root = module.split(".")[0]
                if root in self.BLOCKED_IMPORTS:
                    return f"BlockedOperationError: import from '{module}' is blocked " "in python_repl."
            elif isinstance(node, ast.Name) and node.id in self.BLOCKED_NAMES:
                return f"BlockedOperationError: use of '{node.id}' is blocked " "in python_repl."
            elif isinstance(node, ast.Attribute) and node.attr in self.BLOCKED_ATTRIBUTES:
                return f"BlockedOperationError: access to attribute '{node.attr}' " "is blocked in python_repl."
        return None

    def _execution_error_message(self, e: Exception) -> str:
        """Build the ``ExecutionError:`` message returned to the LLM.

        ``NameError`` gets extra guidance: models frequently try to call the
        agent's OTHER tools (``dataset_store_dataframe``, ``wm_store_result``,
        …) as Python functions inside the REPL. Those are function-calling
        tools, not namespace symbols — steer the model instead of dead-ending.
        """
        msg = f"ExecutionError: {type(e).__name__}: {str(e)}"
        if isinstance(e, NameError):
            msg += (
                ". Hint: only variables/functions visible via list_variables() "
                "exist inside python_repl. Agent tools (e.g. dataset_*, wm_*) "
                "are NOT Python functions — invoke them as separate tool calls. "
                "To hand a DataFrame back, assign it to a variable and declare "
                "it in data_variables."
            )
        return msg

    def _redact_execution_output(self, output: str) -> str:
        """Redact secret-like values before tool output reaches logs or LLMs.

        Redaction is opt-in per agent (``enable_redaction`` flag) — unflagged
        agents get their REPL output verbatim. The flag is read from the
        guards of the current call (FEAT-932): inside a ``ToolManager``
        dispatch that is the dispatching manager's flag, not whatever this
        shared instance was stamped with at registration.
        """
        if not self._output_guards().enable_redaction:
            return output
        return redact_text(output)

    def _serialize_execution_results(self, results: Dict[str, Any]) -> Dict[str, Any]:
        """
        Serialize execution results to make them JSON-compatible.

        Args:
            results: Dictionary of execution results

        Returns:
            JSON-serializable dictionary
        """
        serializable = {}

        for key, value in results.items():
            # Ensure key is a string
            str_key = str(key)

            try:
                # Try to serialize different types of objects
                if isinstance(value, pd.DataFrame):
                    serializable[str_key] = {
                        "_type": "pandas.DataFrame",
                        "data": value.to_dict(orient="records"),
                        "columns": list(value.columns),
                        "index": list(value.index),
                        "shape": value.shape,
                        "dtypes": {col: str(dtype) for col, dtype in value.dtypes.items()},
                    }
                elif isinstance(value, pd.Series):
                    serializable[str_key] = {
                        "_type": "pandas.Series",
                        "data": value.to_dict(),
                        "name": value.name,
                        "dtype": str(value.dtype),
                        "shape": value.shape,
                    }
                elif isinstance(value, np.ndarray):
                    serializable[str_key] = {
                        "_type": "numpy.ndarray",
                        "data": value.tolist(),
                        "shape": value.shape,
                        "dtype": str(value.dtype),
                    }
                elif hasattr(value, "__dict__") and not callable(value):
                    # For custom objects, try to serialize their __dict__
                    serializable[str_key] = {
                        "_type": f"{value.__class__.__module__}.{value.__class__.__name__}",
                        "data": str(value),  # fallback to string representation
                        "attributes": {k: str(v) for k, v in value.__dict__.items() if not k.startswith("_")},
                    }
                elif callable(value):
                    # For functions or callable objects
                    serializable[str_key] = {
                        "_type": "callable",
                        "name": getattr(value, "__name__", str(value)),
                        "data": str(value),
                    }
                else:
                    # Try direct serialization for basic types
                    # Test if it's JSON serializable
                    json_encoder(value)
                    serializable[str_key] = value

            except Exception as e:
                # If all else fails, store as string representation
                self.logger.warning(f"Could not serialize execution result '{str_key}': {e}")
                serializable[str_key] = {
                    "_type": "string_representation",
                    "data": str(value),
                    "original_type": str(type(value)),
                    "serialization_error": str(e),
                }

        return serializable

    def _execute_code(
        self,
        query: str,
        debug: bool = False,
        enforce_security: bool = True,
    ) -> str:
        """Execute Python code and return the result."""
        try:
            if self.sanitize_input_enabled:
                query = sanitize_input(query)

            # capture previous state of locals
            pre_exec_keys = set(self.locals.keys())

            if debug:
                print(f"DEBUG: Executing code:\n{repr(query)}\n" + "=" * 50)

            if not query.strip():
                return ""

            # Parse the query
            try:
                tree = ast.parse(query)
            except SyntaxError as e:
                if debug:
                    print(f"DEBUG: SyntaxError details: {e}")
                    print(f"DEBUG: Query lines: {query.split(chr(10))}")
                return f"SyntaxError: {str(e)}"

            if enforce_security:
                # FEAT-252 (TASK-1614): allowlist-first AST gate (runs before the denylist)
                _allowlist_result = self._code_sanitizer.validate(query)
                if _allowlist_result.is_denied:
                    _reasons = "; ".join(_allowlist_result.reasons[:3])
                    return (
                        f"SecurityError: code denied by allowlist gate — {_reasons}. "
                        "Hint: call list_variables() to inspect available variables/"
                        "DataFrames (globals()/locals()/vars() are not permitted); "
                        "dir(obj) and try/except are allowed; file, network and os "
                        "access are blocked."
                    )

                # Existing denylist as defence-in-depth layer (keep, do NOT remove)
                security_error = self._check_ast_security(tree)
                if security_error:
                    return security_error

            # If empty, return
            if not tree.body:
                return ""

            # ✅ CREATE BUFFER - before any execution
            io_buffer = StringIO()

            # Execute against a SINGLE unified namespace. Passing distinct
            # globals/locals dicts to exec()/eval() makes free-variable lookups
            # inside comprehensions, generator expressions and nested functions
            # resolve as LOAD_GLOBAL — i.e. through `globals` only, never the
            # module-level `locals`. Helper functions or variables defined
            # earlier in the SAME snippet therefore raise NameError when used
            # inside a comprehension (classic exec() scoping trap). `self.locals`
            # is a superset of `self.globals` (globals only ever receives keys
            # copied from locals), so it is safe to use as the unified namespace;
            # keep `self.globals` in sync for any external reader / clone.
            ns = self.locals
            self.globals = ns

            with redirect_stdout(io_buffer):
                # Execute all but the last statement
                if len(tree.body) > 1:
                    try:
                        module = ast.Module(tree.body[:-1], type_ignores=[])
                        exec(ast.unparse(module), ns, ns)
                    except Exception as e:
                        return self._execution_error_message(e)

                # Handle the last statement
                last_statement = tree.body[-1]
                module_end = ast.Module([last_statement], type_ignores=[])
                module_end_str = ast.unparse(module_end)

                # Check if it's an expression that can be evaluated
                if isinstance(last_statement, ast.Expr):
                    with contextlib.suppress(Exception):
                        # Try to evaluate as expression first
                        ret = eval(module_end_str, ns, ns)
                        output = io_buffer.getvalue()

                        if ret is None:
                            return self._redact_execution_output(output)
                        else:
                            result = output + str(ret) if output else str(ret)
                            return self._redact_execution_output(result)

                try:
                    # Try to evaluate as expression first
                    ret = eval(module_end_str, ns, ns)

                    if ret is None:
                        return self._redact_execution_output(io_buffer.getvalue())
                    else:
                        output = io_buffer.getvalue()
                        result = output + str(ret) if output else str(ret)
                        return self._redact_execution_output(result)
                except Exception:
                    # Fall back to execution. This is the common path when the
                    # last statement is an assignment (``result = df.groupby(...)``):
                    # ``eval`` raises a SyntaxError above, so we ``exec`` it here.
                    # Assignments produce no stdout, so append a preview of any
                    # newly-created variables — otherwise the LLM only ever sees
                    # "executed successfully (no output)" and cannot read the data.
                    try:
                        exec(module_end_str, ns, ns)

                        output = io_buffer.getvalue() or ""
                        new_vars = set(self.locals.keys()) - pre_exec_keys
                        if new_vars:
                            report = "\n".join(self._describe_new_var(name, self.locals[name]) for name in new_vars)
                            if output and not output.endswith("\n"):
                                output += "\n"
                            output += report
                        return self._redact_execution_output(output)
                    except Exception as e:
                        return self._execution_error_message(e)

            # Return everything that was captured
            output = io_buffer.getvalue() or ""
            post_exec_keys = set(self.locals.keys())

            if new_vars := post_exec_keys - pre_exec_keys:
                context_report = []
                # generate new report context:
                for var_name in new_vars:
                    val = self.locals[var_name]
                    context_report.append(self._describe_new_var(var_name, val))

                report = "\n".join(context_report)
                if output and not output.endswith("\n"):
                    output += "\n"
                return self._redact_execution_output(output + report)
            return self._redact_execution_output(output)

        except Exception as e:
            return f"{type(e).__name__}: {str(e)}"

    # Max rows / characters used when previewing a newly-created object so the
    # LLM can read the actual data without overflowing the context window.
    _NEW_VAR_PREVIEW_ROWS: int = 20
    _NEW_VAR_PREVIEW_CHARS: int = 4000

    def _describe_new_var(self, var_name: str, val: Any) -> str:
        """Describe a variable created during execution, including a data preview.

        The LLM frequently writes assignment-only snippets (``result = df.groupby(...)``)
        with no trailing expression or ``print``. Without a preview it only sees the
        shape/columns and never the values, so it cannot synthesise an answer and may
        hallucinate a tool failure. This helper appends a bounded ``head()`` preview for
        pandas DataFrame/Series and a ``repr`` preview for small collections/scalars.

        Args:
            var_name: Name the variable was bound to in the REPL namespace.
            val: The value the variable now holds.

        Returns:
            A human/LLM-readable, length-bounded description of the new variable.
        """
        try:
            # pandas DataFrame
            if isinstance(val, pd.DataFrame):
                header = f"🆕 DataFrame Created: '{var_name}' | Shape: {val.shape} " f"| Columns: {list(val.columns)}"
                if val.empty:
                    return f"{header}\n(empty DataFrame)"
                preview = val.head(self._NEW_VAR_PREVIEW_ROWS).to_string()
                if len(val) > self._NEW_VAR_PREVIEW_ROWS:
                    preview += f"\n... ({len(val)} rows total, showing first {self._NEW_VAR_PREVIEW_ROWS})"
                return self._bound_preview(f"{header}\n{preview}")

            # pandas Series
            if isinstance(val, pd.Series):
                header = (
                    f"🆕 Series Created: '{var_name}' | Length: {len(val)} " f"| Name: {val.name} | dtype: {val.dtype}"
                )
                if val.empty:
                    return f"{header}\n(empty Series)"
                preview = val.head(self._NEW_VAR_PREVIEW_ROWS).to_string()
                if len(val) > self._NEW_VAR_PREVIEW_ROWS:
                    preview += f"\n... ({len(val)} values total, showing first {self._NEW_VAR_PREVIEW_ROWS})"
                return self._bound_preview(f"{header}\n{preview}")

            # Small collections / scalars worth showing inline
            if isinstance(val, (dict, list, tuple, set, int, float, str, bool)):
                return self._bound_preview(f"🆕 Variable Created: '{var_name}' | Type: {type(val).__name__}\n{val!r}")

            # Anything else: keep the lightweight type-only report.
            private = " (private)" if var_name.startswith("_") else ""
            return f"🆕 Variable Created: '{var_name}' | Type: {type(val).__name__}{private}"
        except Exception as exc:  # pragma: no cover - defensive, never break execution
            return f"🆕 Variable Created: '{var_name}' | Type: {type(val).__name__} (preview unavailable: {exc})"

    def _bound_preview(self, text: str) -> str:
        """Truncate a preview string to ``_NEW_VAR_PREVIEW_CHARS`` characters."""
        if len(text) > self._NEW_VAR_PREVIEW_CHARS:
            return text[: self._NEW_VAR_PREVIEW_CHARS] + "\n...[truncated]"
        return text

    #: Matches an internally-trapped error string returned by ``_execute_code``
    #: (e.g. ``"KeyError: 'col'"``, ``"SecurityError: ..."``,
    #: ``"ExecutionError: ..."``). Used to report an honest error status instead
    #: of wrapping the error as a successful result.
    _ERROR_OUTPUT_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*(Error|Exception): ")

    def _is_error_output(self, output: Any) -> bool:
        """Return True when REPL output is an internally-trapped error string.

        ``_execute_code`` catches exceptions and the AST/security gates and
        returns them as plain text so the LLM can read and self-correct. This
        detects those error-shaped results so the tool reports ``status=error``
        rather than a misleading "executed successfully".
        """
        if not isinstance(output, str):
            return False
        return bool(self._ERROR_OUTPUT_RE.match(output.lstrip()))

    def _host_gate_check(self, query: str) -> Optional[str]:
        """Cheap, no-round-trip static gate check run HOST-SIDE (FEAT-380 Module 5).

        Mirrors the gate portion of ``_execute_code()`` exactly (allowlist
        validator + AST denylist walk) so a snippet rejected here produces
        the IDENTICAL error string a rejection deep inside ``_execute_code``
        would — whether that happens here (cheap, no worker round-trip) or,
        as defence in depth, is independently re-validated inside the worker
        itself before it ever runs the code (spec G6/AC6: "el host falla
        barato sin round-trip; el worker protege incluso si un caller futuro
        llega sin pasar por la ruta del host").

        Args:
            query: The (already sanitized, if enabled) code snippet.

        Returns:
            An error string if the gate denies ``query``, else ``None``.
        """
        try:
            tree = ast.parse(query)
        except SyntaxError as e:
            return f"SyntaxError: {str(e)}"

        allowlist_result = self._code_sanitizer.validate(query)
        if allowlist_result.is_denied:
            reasons = "; ".join(allowlist_result.reasons[:3])
            return (
                f"SecurityError: code denied by allowlist gate — {reasons}. "
                "Hint: call list_variables() to inspect available variables/"
                "DataFrames (globals()/locals()/vars() are not permitted); "
                "dir(obj) and try/except are allowed; file, network and os "
                "access are blocked."
            )

        return self._check_ast_security(tree)

    async def aclose(self) -> None:
        """Close an existing owned pool once or return a lease. Preserve borrowed executors and in-process behavior.

        Closing never acquires anything: a tool that never used REPL has no
        pool to shut down and no lease to return. Only the instance built by
        ``__init__`` owns (and therefore closes) ``_repl_executor``; session
        clones borrow it and leave it running for their source and sibling
        clones.
        """
        if getattr(self, "_repl_closed", False):
            return
        self._repl_closed = True
        pool, self._worker_pool = self._worker_pool, None
        self._inprocess_handle = None
        try:
            await self._return_repl_lease()
            if pool is not None:
                await pool.shutdown()
            private_dir = getattr(self, "_private_output_dir", None)
            if private_dir is not None:
                # Only an unused directory is removed: exported reports must keep their URLs.
                with contextlib.suppress(OSError):
                    private_dir.rmdir()
                    self._private_output_dir = None
        finally:
            if getattr(self, "_owns_repl_executor", False):
                self._repl_executor.shutdown(wait=False)

    def _allocate_private_output_dir(self) -> Path:
        """Create this instance's exclusive, owner-only output directory for its private worker.

        The directory is ``static_dir/reports/repl_sessions/<session id>``. The session id is unique per tool
        instance and per session clone, so no two private workers share a writable area. Creation is exclusive
        and failures are raised: a worker never starts without its own output directory.

        Areas left unused for ``PARROT_REPL_REPORT_RETENTION_DAYS`` (default 30, ``0`` keeps everything) are
        removed first, with the reports inside them.

        Returns:
            The newly created, resolved directory.

        Raises:
            RuntimeError: The directory cannot be created exclusively under the static directory.
        """
        from parrot.tools.repl_worker.output_area import create_output_area, sweep_expired_areas  # noqa: PLC0415

        # Off the event loop: the sweep walks and deletes directories.
        self._repl_executor.submit(
            sweep_expired_areas, self.static_dir, config.getint("PARROT_REPL_REPORT_RETENTION_DAYS", fallback=30)
        )
        try:
            return create_output_area(self.static_dir, self._session_id)
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"cannot create private REPL output directory for {self._session_id}: {exc}") from exc

    @property
    def effective_output_dir(self) -> Path:
        """Where this instance's files are: the private worker directory once it exists, else ``output_dir``."""
        return getattr(self, "_private_output_dir", None) or self.output_dir

    async def _acquire_worker_pool(self) -> "WorkerPool":
        """Lazily create this tool INSTANCE's dedicated ``WorkerPool``.

        FEAT-380 Module 5: there is no broader "session" concept in
        ``PythonREPLTool`` today (Codebase Contract — "Does NOT Exist"), so
        this tool uses **one worker per tool instance**, matching today's
        existing isolation unit (``self.locals`` is already per-instance,
        never shared across instances). Reusing the real ``WorkerPool``
        class (rather than a bare ``WorkerHandle``) gets TTL eviction,
        crash-restart and orphan-reaping for free instead of re-implementing
        them here — this pool only ever serves the single
        ``self._session_id`` key.

        Returns:
            This instance's ``WorkerPool`` (created on first call).

        Raises:
            RuntimeError: The tool was closed; a closed owner never spawns
                a new pool (FEAT-1046 AC1).
        """
        if getattr(self, "_repl_closed", False):
            raise RuntimeError("PythonREPLTool is closed; its worker pool cannot be reacquired")
        if self._worker_pool is None:
            from parrot.tools.repl_worker import WorkerPool
            from parrot.tools.repl_worker.fs_isolation import landlock_abi

            if landlock_abi() < 1:
                raise RuntimeError(
                    "PythonREPLTool workers need Linux Landlock filesystem isolation, which this host does not "
                    "provide (Linux 5.13+ on x86_64 or aarch64). Only for trusted code, construct the tool with "
                    'execution_mode="inprocess", which runs without an OS sandbox.'
                )

            # Private workers are confined by Landlock (fail closed: a worker
            # that cannot be confined never reports ready) and run in their
            # own exclusive output directory, never the shared report dir.
            # A dropped pool (failed reset) is rebuilt in the directory this instance already owns.
            private_dir = getattr(self, "_private_output_dir", None)
            if private_dir is None or not private_dir.is_dir():
                private_dir = self._allocate_private_output_dir()
            self._private_output_dir = private_dir
            self._worker_pool = WorkerPool(
                config=self._worker_config.model_copy(update={"fs_isolation": True, "chdir_to_output": True}),
                output_dir=str(private_dir),
                repl_kwargs=self._worker_repl_kwargs,
                # Code-review fix (AC1): route every worker's blocking I/O
                # through this instance's OWN dedicated executor (Module 1,
                # TASK-1939) instead of letting WorkerHandle fall back to a
                # self-owned-but-separate one. Without this, `_repl_executor`
                # was created but never actually used anywhere on the
                # code-execution path — dead weight that silently defeated
                # part of what Module 1 shipped to guarantee.
                executor=self._repl_executor,
            )
        return self._worker_pool

    async def _get_leased_handle(self, provider: "Callable[[], AsyncContextManager[WorkerHandle]]") -> "WorkerHandle":
        """Enter the session lease once per clone and return its borrowed worker.

        Args:
            provider: ``_repl_lease_provider``, returning the lease context.

        Raises:
            RuntimeError: The tool is closed, or the leased worker is gone
                (crash or revocation): it is never replaced within the turn.
        """
        lock = getattr(self, "_repl_lease_lock", None)
        if lock is None:
            lock = self._repl_lease_lock = asyncio.Lock()
        async with lock:
            if getattr(self, "_repl_closed", False):
                raise RuntimeError("PythonREPLTool is closed; its worker pool cannot be reacquired")
            handle = getattr(self, "_repl_lease_handle", None)
            if handle is not None and not handle.is_alive:
                self._repl_lease_uncertain = True
                raise RuntimeError("REPL session lease lost its worker; its variables are gone")
            if handle is not None and self._pending_worker_reset:
                self._repl_lease_uncertain = True
                await self._exit_repl_lease()
                handle = None
            if handle is None:
                self._pending_worker_reset = False
                stack = contextlib.AsyncExitStack()
                handle = await stack.enter_async_context(provider())
                self._repl_lease_stack, self._repl_lease_handle = stack, handle
            return handle

    async def _exit_repl_lease(self) -> None:
        """Exit the entered lease, if any (``_repl_lease_lock`` held)."""
        stack = getattr(self, "_repl_lease_stack", None)
        self._repl_lease_stack = self._repl_lease_handle = None
        uncertain = getattr(self, "_repl_lease_uncertain", False)
        retire_requested = getattr(self, "_retire_requested", False)
        self._repl_lease_uncertain = False
        if stack is None:
            return
        if retire_requested:
            from .repl_worker.registry import _LeaseRetirementRequested

            error = _LeaseRetirementRequested()
            await stack.__aexit__(type(error), error, None)
        elif uncertain:
            error = _ReplLeaseUncertain()
            await stack.__aexit__(type(error), error, None)
        else:
            await stack.aclose()

    async def _return_repl_lease(self) -> None:
        """Return the session lease; a tool that never entered one does nothing."""
        lock = getattr(self, "_repl_lease_lock", None)
        if lock is None:
            return
        async with lock:
            await self._exit_repl_lease()

    async def _get_worker_handle(self):
        """Return this instance's live worker, applying any pending reset first.

        Returns:
            A live ``WorkerHandle`` bound to ``self._session_id``.

        Raises:
            Exception: Whatever the pool/handle raises if the worker cannot
                be started (``WorkerPoolExhaustedError``, spawn failures,
                …) — propagated to the caller (FEAT-380 G8/AC8: no
                in-process ``exec()`` fallback; the caller reports this as
                an explicit error instead).
        """
        if self._execution_mode == "inprocess":
            return self._get_inprocess_handle()
        provider = getattr(self, "_repl_lease_provider", None)
        if provider is not None:
            return await self._get_leased_handle(provider)
        pool = await self._acquire_worker_pool()
        if self._pending_worker_reset:
            self._pending_worker_reset = False
            stale = await pool.acquire(self._session_id)
            try:
                await stale.kill()
            finally:
                await pool.release(self._session_id)
            # WorkerPool.acquire() below sees the now-dead handle and
            # transparently spawns a fresh one (its own crash-restart path,
            # TASK-1942) — the namespace is intentionally cleared.
        private_dir = getattr(self, "_private_output_dir", None)
        if private_dir is not None:
            # Marks the area as in use, so that the retention sweep keeps it.
            with contextlib.suppress(OSError):
                os.utime(private_dir)
        return await pool.acquire(self._session_id)

    @property
    def execution_mode(self) -> str:
        """``"worker"`` or ``"inprocess"`` — resolved once at construction."""
        return self._execution_mode

    def _get_inprocess_handle(self):
        """Return this instance's ``InProcessHandle`` (``execution_mode="inprocess"``).

        Created lazily, bound to THIS instance's ``locals``/``globals`` and
        ``_repl_executor`` — so a ``PythonPandasTool`` session clone gets its
        own handle over its own copied namespace, matching the one-worker-
        per-instance isolation unit of the worker path.

        Returns:
            A live ``InProcessHandle`` sharing ``WorkerHandle``'s surface.

        Raises:
            RuntimeError: The tool was closed; a closed owner never
                recreates an in-process handle either (FEAT-1046 AC1).
        """
        if getattr(self, "_repl_closed", False):
            raise RuntimeError("PythonREPLTool is closed; its worker pool cannot be reacquired")
        from parrot.tools.repl_worker.inprocess import InProcessHandle
        from parrot.tools.repl_worker.protocol import WorkerConfig

        handle = self._inprocess_handle
        if self._pending_worker_reset:
            # Mirror what a worker restart gives the worker path: an EMPTY
            # namespace (only the bootstrap bindings) and a NEW handle
            # object, so `PythonPandasTool._get_worker_handle()` detects the
            # swap by identity and re-seeds its DataFrames.
            self._pending_worker_reset = False
            self.locals.clear()
            self.globals.clear()
            self._setup_environment()
            PythonREPLTool._bootstrapped = False
            self._bootstrap()
            handle = None
        if handle is None or not handle.is_alive:
            config = self._worker_config or WorkerConfig()
            # FEAT-521: the observer/interrupt/memory guardrails only exist
            # for the spawned-process path — nothing can be measured or
            # killed per snippet without process isolation (spec Non-Goals).
            # Debug-log once per handle so an operator who set these on a
            # `WorkerConfig` shared with `execution_mode="inprocess"` can see
            # why they have no effect, without implying in-process enforcement.
            self.logger.debug(
                "PythonREPLTool: execution_mode='inprocess' — WorkerConfig's observer/"
                "interrupt/memory guardrails (observer_poll_ms=%s, memory_soft_limit_bytes=%s, "
                "memory_hard_limit_bytes=%s, interrupt_before_kill=%s) are ignored; "
                "InProcessHandle.verdict() always reports 'unavailable'.",
                config.observer_poll_ms,
                config.memory_soft_limit_bytes,
                config.memory_hard_limit_bytes,
                config.interrupt_before_kill,
            )
            handle = InProcessHandle(self, executor=self._repl_executor, deadline_ms=config.deadline_ms)
            self._inprocess_handle = handle
        return handle

    async def end_session(self) -> Literal["retired", "scheduled", "no_worker"]:
        """Retire the bound worker without allocation. In-process and unused tools return no_worker.

        A turn-owned clone keeps its worker so the host can still read results;
        it refuses new model execution and ``aclose()`` retires the worker at
        turn exit. Any other tool delegates to ``WorkerPool.retire_session()``.

        Returns:
            ``"retired"``, ``"scheduled"`` or ``"no_worker"``.
        """
        provider = getattr(self, "_repl_lease_provider", None)
        if provider is not None and self.execution_mode == "worker":
            if getattr(self, "_repl_lease_handle", None) is None or getattr(self, "_repl_lease_stack", None) is None:
                return "no_worker"
            self._retire_requested = True
            return "scheduled"
        if self._execution_mode == "inprocess" or self._worker_pool is None:
            return "no_worker"
        if getattr(self, "_repl_turn_owned", False):
            self._retire_requested = True
            return "scheduled"
        return await self._worker_pool.retire_session(self._session_id)

    @contextlib.asynccontextmanager
    async def _worker_session(self) -> "AsyncIterator[WorkerHandle | InProcessHandle]":
        """Acquire this instance's worker for one operation, releasing it after.

        A leased worker is borrowed until turn exit and is not released here.

        Code-review fix (post-TASK-1945): ``WorkerPool.release()`` existed
        (TASK-1942) but was never called from anywhere in this class — every
        namespace-API call and every ``_execute()`` acquired a handle via
        ``_get_worker_handle()`` and never told the pool the operation was
        done. ``WorkerPool.acquire()`` does refresh ``_last_active`` on every
        call, so idle-TTL eviction (AC12) wasn't silently broken, but a
        session that finished a long-running call was never explicitly
        marked idle-from-now either. Routing every worker touch through this
        context manager restores the intended acquire/release pairing
        without changing any of the pool's own eviction semantics.

        Yields:
            A live ``WorkerHandle`` bound to ``self._session_id``.
        """
        handle = await self._get_worker_handle()
        try:
            yield handle
        except BaseException:
            self._repl_lease_uncertain = True
            raise
        finally:
            pool = self._worker_pool
            if pool is not None and handle is not getattr(self, "_repl_lease_handle", None):
                await pool.release(self._session_id)

    async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:
        """
        Execute Python code asynchronously (AbstractTool interface).

        FEAT-380 (Sandbox Hardening, Module 5): code no longer runs
        in-process — the host gate (allowlist + AST denylist) still fails
        cheap without a round-trip, but actual execution happens in this
        instance's persistent worker process via ``WorkerHandle``/
        ``WorkerPool``. There is **no automatic in-process ``exec()``
        fallback** (G8/AC8): if the worker cannot start, this returns an
        explicit G5 error dict instead. The only way to run in-process is
        the explicit ``execution_mode="inprocess"`` escape hatch
        (``InProcessHandle``), chosen at construction time — never
        silently on failure.

        Args:
            code: Python code to execute
            debug: Enable debug mode
            **kwargs: Additional arguments

        Returns:
            The execution output string on success, or a ``{status, result,
            error}`` dict when the code raised, was blocked, or the worker
            died — so the framework records an error instead of reporting a
            failed run as a success. The error text is preserved in
            ``result`` so the LLM still sees it.
        """
        if getattr(self, "_retire_requested", False):
            detail = "This REPL session was ended and runs no more code; its variables will be discarded."
            return {"status": "error", "result": f"ToolError: {detail}", "error": detail}

        try:
            self.logger.info(f"Executing Python code: {code[:100]}...")

            query = sanitize_input(code) if self.sanitize_input_enabled else code

            # Host gate first — cheap rejection, no worker round-trip.
            gate_error = self._host_gate_check(query)
            if gate_error:
                self.logger.warning("Tool %s code rejected by host gate: %s", self.name, gate_error[:200])
                return {"status": "done_with_errors", "result": gate_error, "error": gate_error}

            async with self._worker_session() as handle:
                output = await handle.execute(query, debug=debug)
        except Exception as e:
            # FEAT-500 (G3/AC5): never surface a blank error. A bare
            # `TimeoutError()` has `str(e) == ''`, which is exactly how the
            # cold-start incident reached the LLM as
            # "Error executing Python code: " / ValueError('').
            detail = str(e) or type(e).__name__
            self.logger.error("Error executing Python code: %s", detail)
            self._repl_lease_uncertain = True
            msg = f"ToolError: {type(e).__name__}: {detail}"
            return {"status": "error", "result": msg, "error": detail}

        # The worker already classifies error-shaped output into the
        # {status, result, error} dict shape itself (it runs the exact same
        # `_execute_code`/`_is_error_output` this class always has) — a dict
        # here is either that classification or a namespace-loss error after
        # a timeout/crash. Pass it through as-is; only redact plain success
        # strings (mirrors `_execute_code`'s own redaction of success paths
        # only, never of gate/error messages).
        if isinstance(output, dict):
            self._repl_lease_uncertain = True
            self.logger.warning(
                "Tool %s code execution returned an error: %s",
                self.name,
                str(output)[:200],
            )
            return output
        return self._redact_execution_output(output)

    async def get_var(self, name: str) -> Any:
        """Read one namespace variable from this instance's worker (namespace API).

        Args:
            name: Variable name in the REPL namespace.

        Returns:
            The variable's current value.
        """
        async with self._worker_session() as handle:
            return await handle.get_var(name)

    async def set_var(self, name: str, value: Any) -> None:
        """Write one namespace variable in this instance's worker (namespace API).

        Args:
            name: Variable name to bind in the REPL namespace.
            value: Value to assign.
        """
        async with self._worker_session() as handle:
            await handle.set_var(name, value)

    async def list_vars(self) -> List[str]:
        """List variable names currently in this instance's worker namespace."""
        async with self._worker_session() as handle:
            return await handle.list_vars()

    async def snapshot(self) -> Dict[str, Any]:
        """Return a serializable dump of this instance's worker namespace."""
        async with self._worker_session() as handle:
            return await handle.snapshot()

    async def inject_dataframe(self, name: str, df: Any) -> None:
        """Inject a DataFrame into this instance's worker via Arrow IPC/shm (FEAT-380 Module 7).

        Args:
            name: Variable name to bind the DataFrame to in the REPL namespace.
            df: The ``pandas.DataFrame`` to inject.
        """
        async with self._worker_session() as handle:
            await handle.inject_dataframe(name, df)

    def execute_sync(self, code: str, debug: bool = False) -> str:
        """
        Execute Python code synchronously.

        Args:
            code: Python code to execute
            debug: Enable debug mode

        Returns:
            Execution result as string
        """
        return self._execute_code(code, debug)

    def get_environment_info(self) -> Dict[str, Any]:
        """Get information about the current REPL environment."""
        info = {
            "python_version": sys.version,
            "pandas_version": pd.__version__,
            "numpy_version": np.__version__,
            "output_directory": str(self.effective_output_dir),
            "locals_count": len(self.locals),
            "globals_count": len(self.globals),
            "execution_results_keys": list(self.locals.get("execution_results", {}).keys()),
            "bootstrapped": self._bootstrapped,
        }
        return info

    def reset_environment(self) -> None:
        """Reset the REPL environment to its initial state.

        FEAT-380 Module 5: resetting now means killing and replacing this
        instance's WORKER (where code actually executes) on its next use —
        the namespace is intentionally cleared, matching a fresh worker's
        empty namespace. This method's public signature stays synchronous,
        so it only flags the worker for replacement here; ``_execute()``/the
        namespace API kill + lazily respawn it (this tool's existing "lazy
        start" pattern already works this way — see ``_get_worker_handle``).
        The host's OWN instance still re-bootstraps below unchanged, since
        external call sites not yet ported to the namespace API (TASK-1944)
        still read ``self.locals``/``self.globals`` directly.
        """
        self.logger.info("Resetting Python REPL environment...")

        # Clear execution results
        if "execution_results" in self.locals:
            self.locals["execution_results"].clear()

        # Re-setup the environment
        self._setup_environment()

        # Re-bootstrap
        PythonREPLTool._bootstrapped = False
        self._bootstrap()

        # FEAT-380 Module 5: the WORKER that actually executes code is
        # killed + replaced lazily on the next `_execute()`/namespace-API
        # call (never here — this method stays synchronous).
        self._pending_worker_reset = True

        self.logger.info("Python REPL environment reset complete")

    def save_execution_results(self, filename: Optional[str] = None) -> Dict[str, Any]:
        """
        Save current execution results to a JSON file.

        Args:
            filename: Optional filename for the output file

        Returns:
            Dictionary with file information
        """
        if not filename:
            filename = self.generate_filename("execution_results", ".json")

        file_path = self.effective_output_dir / filename
        file_path = self.validate_output_path(file_path)

        # Get execution results
        execution_results = self.locals.get("execution_results", {})

        # Serialize execution results safely
        serializable_results = self._serialize_execution_results(execution_results)

        # Save to file
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(json_encoder(serializable_results))

            file_url = self.to_static_url(file_path)

            return {
                "filename": filename,
                "file_path": str(file_path),
                "file_url": file_url,
                "results_count": len(execution_results),
                "serializable_count": len(serializable_results),
                "saved_at": self.generate_filename("", "", include_timestamp=True),
            }

        except Exception as e:
            raise ValueError(f"Error saving execution results: {e}") from e

    def load_execution_results(self, file_path: Union[str, Path]) -> Dict[str, Any]:
        """
        Load execution results from a JSON file.

        Args:
            file_path: Path to the JSON file

        Returns:
            Dictionary with loading information
        """
        file_path = Path(file_path)

        if not file_path.exists():
            raise ValueError(f"File not found: {file_path}")

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                serialized_results = json_decoder(f.read())

            # Deserialize the results
            results = self._deserialize_execution_results(serialized_results)

            # Update execution results
            self.locals["execution_results"].update(results)

            return {
                "file_path": str(file_path),
                "results_loaded": len(results),
                "total_results": len(self.locals["execution_results"]),
                "loaded_at": self.generate_filename("", "", include_timestamp=True),
            }

        except Exception as e:
            raise ValueError(f"Error loading execution results: {e}") from e

    def _deserialize_execution_results(self, serialized_results: Dict[str, Any]) -> Dict[str, Any]:
        """
        Deserialize execution results from JSON-compatible format.

        Args:
            serialized_results: Dictionary of serialized results

        Returns:
            Dictionary with deserialized objects where possible
        """
        results = {}

        for key, value in serialized_results.items():
            try:
                if isinstance(value, dict) and "_type" in value:
                    obj_type = value["_type"]

                    if obj_type == "pandas.DataFrame":
                        # Reconstruct DataFrame
                        df = pd.DataFrame(value["data"])
                        if "columns" in value:
                            df.columns = value["columns"]
                        results[key] = df

                    elif obj_type == "pandas.Series":
                        # Reconstruct Series
                        series = pd.Series(value["data"])
                        if "name" in value:
                            series.name = value["name"]
                        results[key] = series

                    elif obj_type == "numpy.ndarray":
                        # Reconstruct numpy array
                        arr = np.array(value["data"])
                        if "shape" in value:
                            arr = arr.reshape(value["shape"])
                        results[key] = arr

                    elif obj_type in ["string_representation", "callable"]:
                        # Keep as metadata dict for non-reconstructible objects
                        results[key] = value

                    else:
                        # For other custom types, keep the serialized representation
                        results[key] = value
                else:
                    # Direct value
                    results[key] = value

            except Exception as e:
                self.logger.warning(f"Could not deserialize execution result '{key}': {e}")
                # Keep the serialized version
                results[key] = value

        return results

    def __call__(self, code: str, debug: bool = False) -> str:
        """Make the tool callable for backward compatibility."""
        return self.execute_sync(code, debug)

    @contextlib.contextmanager
    def safe_execution_context(self):
        """Context manager for safe code execution that prevents crashes."""
        old_excepthook = sys.excepthook

        def safe_excepthook(exc_type, exc_value, exc_traceback):
            """Custom exception hook that prevents crashes from matplotlib issues."""
            if exc_type is RuntimeError and "main thread is not in main loop" in str(exc_value):
                self.logger.warning("Caught matplotlib threading issue, continuing...")
                return
            elif exc_type is RuntimeError and "Calling Tcl from different apartment" in str(exc_value):
                self.logger.warning("Caught matplotlib Tcl issue, continuing...")
                return
            else:
                # Call the original exception hook for other exceptions
                old_excepthook(exc_type, exc_value, exc_traceback)

        try:
            sys.excepthook = safe_excepthook
            yield
        finally:
            sys.excepthook = old_excepthook

    def execute_code_safely(self, code: str, debug: bool = False) -> str:
        """Execute code with maximum safety against crashes."""
        with self.safe_execution_context():
            return self._execute_code(code, debug)
