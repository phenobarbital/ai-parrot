"""Root conftest.py for the worktree.

Ensures the worktree's package sources take precedence over the main-repo
editable installs registered via .pth files in site-packages.  Without this,
pytest would silently import from the main-repo sources, making feature
changes invisible to tests.

IMPORTANT: The packages/ai-parrot/tests/conftest.py installs lightweight stubs
for many ``parrot.*`` modules via ``sys.modules.setdefault()``.  That conftest
is processed AFTER this root conftest — so we must ensure that the real
``parrot.models.responses`` (and ``parrot.clients.base``) are fully imported
and registered in ``sys.modules`` BEFORE the test conftest runs.  Once
``sys.modules[key]`` is populated, ``setdefault`` is a no-op.

FEAT-125 NOTE: parrot.interfaces.file and parrot.tools.filemanager were added
by FEAT-124 and depend on navigator.utils.file symbols that aren't present in
the currently-installed navigator version.  We stub those out here so ALL
test suites can collect without requiring the newer navigator.
"""

import sys
import os
import re
import types

import importlib
import importlib.util

import pytest

# Worktree root — the directory that contains THIS file.
_WORKTREE_ROOT = os.path.dirname(os.path.abspath(__file__))


def _load_tests_helper(repo_root: str, filename: str, module_name: str):
    """Import ``tests/<filename>`` by absolute path under a fixed ``sys.modules`` key.

    See ``_load_fspath_guard`` for why helpers under ``tests/`` are never
    imported by module name. The fixed key means every caller shares ONE
    module instance.

    Args:
        repo_root: Absolute path of the repository/worktree root.
        filename: File name of the helper inside ``<repo_root>/tests``.
        module_name: The ``sys.modules`` key to register the helper under.

    Returns:
        The loaded helper module.
    """
    cached = sys.modules.get(module_name)
    if cached is not None:
        return cached
    path = os.path.join(repo_root, "tests", filename)
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise ImportError(f"cannot load the test helper {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _load_fspath_guard(repo_root: str):
    """Import ``tests/mock_fspath_guard.py`` by path, not by module name.

    It cannot be imported as ``tests.mock_fspath_guard``: nine directories
    in this workspace are ``tests`` packages, and which one the name
    resolves to depends on pytest's rootdir and sys.path order — so the
    import would be ambiguous, and silently wrong rather than loudly
    broken. Loading by absolute path removes the question. The fixed
    ``sys.modules`` key means every conftest that calls this shares ONE
    module instance instead of registering the guard twice.

    Args:
        repo_root: Absolute path of the repository/worktree root.

    Returns:
        The loaded guard module.
    """
    return _load_tests_helper(repo_root, "mock_fspath_guard.py", "parrot_mock_fspath_guard")


# ---------------------------------------------------------------------------
# Leaked ``MagicMock/`` directories — a test owns every artifact it creates
# ---------------------------------------------------------------------------
# A MagicMock reaching a filesystem path materialises a ``MagicMock/<mock
# name>/<id>`` tree under the CWD (``MagicMock.__fspath__()``).  Importing
# these two names registers the autouse cleanup fixture and the session-level
# sweep that delete it; see tests/mock_fspath_guard.py for the full rationale.
if _WORKTREE_ROOT not in sys.path:
    sys.path.insert(0, _WORKTREE_ROOT)

_guard = _load_fspath_guard(_WORKTREE_ROOT)
_cleanup_mock_fspath_artifacts = _guard._cleanup_mock_fspath_artifacts  # noqa: F401 - registers the fixture
pytest_sessionfinish = _guard.pytest_sessionfinish  # noqa: F401 - registers the session hook

# `import parrot` (navconfig.conf) moves the cwd to the main checkout while the conftests load, and
# pytest-xdist starts its workers from the cwd: restore the invocation directory before it does, or the
# workers of a worktree run collect the main checkout's test files (FEAT-912, tests/xdist_invocation_dir.py).
pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook
    _WORKTREE_ROOT, "xdist_invocation_dir.py", "parrot_xdist_invocation_dir"
).pytest_sessionstart

# FEAT-1103: machine settings and async bridges for stateful suites; the package conftests bind the same module.
_stateful = _load_tests_helper(_WORKTREE_ROOT, "stateful_support.py", "parrot_stateful_support")
stateful_support = _stateful.stateful_support
stateful_working_memory = _stateful.stateful_working_memory

# Prepend the worktree package src directories so they shadow the main-repo
# editable-install .pth entries.
_EXTRA_PATHS = [
    # Worktree root — exposes scripts/ to tests (FEAT-145 / TASK-994).
    _WORKTREE_ROOT,
    # ai-parrot core: prepend worktree src so changes are visible to tests.
    os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot", "src"),
    # ai-parrot-loaders: include worktree version.
    os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-loaders", "src"),
    # ai-parrot-visualizations: FEAT-324 adds interactive_html.py to the
    # parrot.outputs.a2ui_renderers PEP 420 namespace (merged via
    # pkgutil.extend_path in parrot/outputs/__init__.py, which walks
    # sys.path) — without this entry the namespace merge only ever finds
    # the main-repo editable-install copy, hiding worktree-local renderer
    # changes entirely.
    os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-visualizations", "src"),
    # ai-parrot-tools: also include worktree version.
    os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-tools", "src"),
    # ai-parrot-server: FEAT-204 adds new modules (SuspendingWebHumanTool,
    # SuspendedExecutionStore) — prepend worktree src so they shadow the
    # main-repo editable install.
    os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-server", "src"),
    # ai-parrot-integrations: FEAT-261 adds auth.py — prepend worktree src
    # so the new module is discoverable by tests.
    os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-integrations", "src"),
]
for _p in reversed(_EXTRA_PATHS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# FEAT-204: Extend the parrot namespace package __path__ to include the
# worktree's package sources.  The `parrot` namespace package (namespace
# __init__.py loaded from the editable install) holds a __path__ list that
# Python uses to locate sub-packages.  Simply inserting the worktree src
# into sys.path is not enough because Python follows parrot.__path__ for
# sub-package lookup.  We must prepend the worktree's parrot directory to
# parrot.__path__ AND parrot.human.__path__ (and parrot.handlers.__path__)
# so that worktree-specific modules shadow the main-repo copies.
try:
    import parrot as _parrot_pkg

    _wt_parrot_src = os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot", "src", "parrot")
    _wt_server_src = os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-server", "src", "parrot")
    _wt_integrations_src = os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-integrations", "src", "parrot")
    for _wt_dir in [_wt_integrations_src, _wt_server_src, _wt_parrot_src]:
        if _wt_dir not in _parrot_pkg.__path__:
            _parrot_pkg.__path__.insert(0, _wt_dir)
except Exception:
    pass  # If parrot isn't importable yet, the sys.path insertion above covers it

# FEAT-226: Extend parrot_tools.__path__ so that new submodules added in this
# worktree (advisory_engine, soc2_advisory) are discoverable even when
# parrot_tools was already cached from the main-repo editable install.
try:
    import parrot_tools as _parrot_tools_pkg

    _wt_parrot_tools_src = os.path.join(_WORKTREE_ROOT, "packages", "ai-parrot-tools", "src", "parrot_tools")
    if _wt_parrot_tools_src not in _parrot_tools_pkg.__path__:
        _parrot_tools_pkg.__path__.insert(0, _wt_parrot_tools_src)
    # Also extend the security sub-package path
    import parrot_tools.security as _pt_security

    _wt_security_src = os.path.join(_wt_parrot_tools_src, "security")
    if _wt_security_src not in _pt_security.__path__:
        _pt_security.__path__.insert(0, _wt_security_src)
except Exception:
    pass  # Non-fatal; the sys.path insertion above is sufficient in most cases

# After updating parrot.__path__, invalidate cached parrot.human / parrot.handlers
# so they are re-found from the updated path.
for _key in list(sys.modules.keys()):
    if (
        _key == "parrot.human"
        or _key.startswith("parrot.human.")
        or _key == "parrot.handlers.web_hitl"
        or _key == "parrot.handlers.agent"
    ):
        del sys.modules[_key]

# ── navigator.utils.file stubs (pre-FEAT-124 navigator compatibility) ──────
# FEAT-124 added parrot.interfaces.file and parrot.tools.filemanager that
# import symbols from navigator.utils.file which only exist in
# navigator-api >= 2.15.  Stub them before any parrot package is imported.
try:
    import navigator.utils.file as _nuf

    _FileManagerInterface = type(
        "FileManagerInterface",
        (),
        {"__init__": lambda self, *a, **kw: None},
    )
    _FileMetadata = type("FileMetadata", (), {})
    _LocalFileManager = type("LocalFileManager", (_FileManagerInterface,), {})
    _TempFileManager = type("TempFileManager", (_FileManagerInterface,), {})
    _FileManagerFactory = type(
        "FileManagerFactory",
        (),
        {
            "get": staticmethod(lambda *a, **kw: _LocalFileManager()),
            "create": staticmethod(lambda *a, **kw: _LocalFileManager()),
        },
    )

    for _attr, _val in [
        ("FileManagerInterface", _FileManagerInterface),
        ("FileMetadata", _FileMetadata),
        ("LocalFileManager", _LocalFileManager),
        ("TempFileManager", _TempFileManager),
        ("FileManagerFactory", _FileManagerFactory),
    ]:
        if not hasattr(_nuf, _attr):
            setattr(_nuf, _attr, _val)

    # navigator.utils.file.abstract stub
    _nuf_abstract = types.ModuleType("navigator.utils.file.abstract")
    _nuf_abstract.FileManagerInterface = _FileManagerInterface
    _nuf_abstract.FileMetadata = _FileMetadata
    sys.modules.setdefault("navigator.utils.file.abstract", _nuf_abstract)

    # issue:265b7797ae9b — only shim parrot.interfaces.file when the REAL
    # package cannot be imported.  The shim is a plain ModuleType, i.e. not a
    # package, so once it is registered every later
    # `from parrot.interfaces.file.<sub> import ...` fails with
    # "'parrot.interfaces.file' is not a package" — and whether it fails
    # depends on pytest's collection order.  The navigator.utils.file
    # back-fill above is what makes the real import succeed, so probe AFTER it.
    try:
        import parrot.interfaces.file as _real_parrot_interfaces_file  # noqa: F401

        _parrot_interfaces_file_is_real = True
    except Exception:  # noqa: BLE001
        _parrot_interfaces_file_is_real = False

    if not _parrot_interfaces_file_is_real:
        # parrot.interfaces.file shim
        _parrot_interfaces_file = types.ModuleType("parrot.interfaces.file")
        _parrot_interfaces_file.FileManagerInterface = _FileManagerInterface
        _parrot_interfaces_file.FileMetadata = _FileMetadata
        _parrot_interfaces_file.LocalFileManager = _LocalFileManager
        _parrot_interfaces_file.TempFileManager = _TempFileManager
        _parrot_interfaces_file.S3FileManager = type("S3FileManager", (_FileManagerInterface,), {})
        _parrot_interfaces_file.GCSFileManager = type("GCSFileManager", (_FileManagerInterface,), {})
        sys.modules.setdefault("parrot.interfaces.file", _parrot_interfaces_file)

        # parrot.interfaces.file.abstract sub-module stub (required by overflow.py)
        _parrot_interfaces_file_abstract = types.ModuleType("parrot.interfaces.file.abstract")
        _parrot_interfaces_file_abstract.FileManagerInterface = _FileManagerInterface
        _parrot_interfaces_file_abstract.FileMetadata = _FileMetadata
        sys.modules.setdefault("parrot.interfaces.file.abstract", _parrot_interfaces_file_abstract)

        # parrot.interfaces.file.s3 sub-module stub (required by s3_overflow.py)
        _parrot_interfaces_file_s3 = types.ModuleType("parrot.interfaces.file.s3")
        _parrot_interfaces_file_s3.S3FileManager = _parrot_interfaces_file.S3FileManager
        sys.modules.setdefault("parrot.interfaces.file.s3", _parrot_interfaces_file_s3)

        # parrot.interfaces.file.local sub-module stub (required by various modules)
        _parrot_interfaces_file_local = types.ModuleType("parrot.interfaces.file.local")
        _parrot_interfaces_file_local.LocalFileManager = _LocalFileManager
        sys.modules.setdefault("parrot.interfaces.file.local", _parrot_interfaces_file_local)

        # parrot.interfaces.file.gcs sub-module stub
        _parrot_interfaces_file_gcs = types.ModuleType("parrot.interfaces.file.gcs")
        _parrot_interfaces_file_gcs.GCSFileManager = _parrot_interfaces_file.GCSFileManager
        sys.modules.setdefault("parrot.interfaces.file.gcs", _parrot_interfaces_file_gcs)

    # parrot.tools.filemanager stub
    _parrot_tools_fm = types.ModuleType("parrot.tools.filemanager")
    _parrot_tools_fm.FileManagerFactory = _FileManagerFactory
    sys.modules.setdefault("parrot.tools.filemanager", _parrot_tools_fm)

except Exception:  # noqa: BLE001
    pass  # If navigator isn't available at all, downstream errors will be informative

# Force the real parrot.models.responses to be imported NOW (before the
# test conftest registers its stub via setdefault).  The test conftest's
# _install_parrot_stubs() uses setdefault so it won't override a module
# that's already present.
# ── Cython extension stubs (compiled .so files absent in git worktrees) ─────
# Worktrees contain only the .pyx sources, not the compiled .so modules.
# Inject minimal pure-Python stubs so that package __init__ files can import
# from Cython extensions without needing the compiled extensions present.

# parrot.utils.types (SafeDict)
if "parrot.utils.types" not in sys.modules:
    _utils_types_mod = types.ModuleType("parrot.utils.types")

    class _SafeDict(dict):
        """Pure-Python stand-in for the Cython SafeDict."""

        def __missing__(self, key):
            return None

    _utils_types_mod.SafeDict = _SafeDict
    sys.modules["parrot.utils.types"] = _utils_types_mod

# parrot.utils.parsers.toml (TOMLParser)
if "parrot.utils.parsers.toml" not in sys.modules:
    _parsers_toml_mod = types.ModuleType("parrot.utils.parsers.toml")

    class _TOMLParser:
        """Pure-Python stand-in for the Cython TOMLParser."""

        def __init__(self, *args, **kwargs):
            pass

        def parse(self, content: str) -> dict:
            import tomllib as _tomllib  # type: ignore[import]

            return _tomllib.loads(content)

    _parsers_toml_mod.TOMLParser = _TOMLParser
    sys.modules["parrot.utils.parsers.toml"] = _parsers_toml_mod
    # Ensure the parsers package is visible too
    if "parrot.utils.parsers" not in sys.modules:
        _parsers_pkg = types.ModuleType("parrot.utils.parsers")
        _parsers_pkg.TOMLParser = _TOMLParser
        sys.modules["parrot.utils.parsers"] = _parsers_pkg

for _mod_name in (
    "parrot.models.responses",
    "parrot.clients.base",
    # FEAT-176: ensure the real parrot.bots.abstract (with EventEmitterMixin)
    # is loaded before the test conftest installs its lightweight stub.
    "parrot.bots.abstract",
):
    if _mod_name not in sys.modules:
        try:
            importlib.import_module(_mod_name)
        except ImportError:
            pass  # noqa: S110 — some deps may not be available in all envs


# ---------------------------------------------------------------------------
# Optional-dependency skipping (CI)
#
# The GitHub CI jobs run `uv sync --package <pkg>`, which installs a package's
# BASE dependencies only — no extras, and no sibling workspace packages. A
# large part of the suite imports modules that only arrive via an extra
# (selenium, aioquic, aiogram, ...), so on a runner those modules fail to
# import and pytest reports a collection ERROR for the whole file.
#
# Rather than let any ImportError pass silently — which would hide real
# breakage and make a green run meaningless — we skip ONLY for the explicit
# allowlist below, and print a summary of everything that was skipped.
#
# The finder is appended LAST to sys.meta_path, so it is consulted only after
# every real finder has failed: reaching it means the module is genuinely not
# installed. Anything not on this list still fails loudly.
# ---------------------------------------------------------------------------
OPTIONAL_DEPENDENCIES: frozenset[str] = frozenset(
    {
        # --- third-party, provided by an extra ---
        "aiogram",  # ai-parrot[telegram]
        "aioquic",  # MCP QUIC transport (NOT declared by any extra — see note)
        "anthropic",  # ai-parrot[anthropic]
        "claude_agent_sdk",  # ai-parrot[claude-agent]
        "docx",  # ai-parrot-loaders[pdf] (python-docx)
        "fitz",  # PyMuPDF
        "markdownify",
        "markitdown",
        "microsoft_agents",  # ai-parrot[integrations]
        "msgraph",  # office365 toolkit
        "pptx",  # python-pptx
        "selenium",  # ai-parrot[agents]
        "seleniumwire",
        "sentence_transformers",
        "rustworkx",
        "xai_sdk",  # ai-parrot[xai]
        # --- sibling workspace packages a single-package sync does not install ---
        "parrot_formdesigner",
    }
)

#: Dotted submodules whose PARENT is installed but whose own extra is not.
OPTIONAL_SUBMODULES: frozenset[str] = frozenset(
    {
        "google.genai",
        "mcp.client",
        "parrot.integrations.oauth2",
    }
)

_SKIPPED_OPTIONAL: dict[str, int] = {}

_MISSING_RE = re.compile(r"No module named '([^']+)'")
_CANNOT_IMPORT_RE = re.compile(r"cannot import name '([^']+)' from '([^']+)'")

#: Distribution names that appear in hand-written "install X" ImportError
#: messages but differ from the import name.
_ALIASES: dict[str, str] = {
    "xai-sdk": "xai_sdk",
    "python-pptx": "pptx",
    "python-docx": "docx",
    "selenium-wire": "seleniumwire",
    "sentence-transformers": "sentence_transformers",
}


def _is_optional(name: str) -> str | None:
    """Return the canonical allowlisted module for ``name``, if it is one."""
    name = _ALIASES.get(name, name)
    if name in OPTIONAL_SUBMODULES or name.split(".")[0] in OPTIONAL_DEPENDENCIES:
        return name
    return None


def _scan_message(msg: str) -> str | None:
    """Find an allowlisted dependency named anywhere in an ImportError message.

    Several modules raise a hand-written ImportError ("GrokClient requires the
    'xai-sdk' package", "No PowerPoint processing backend available. Install
    'markitdown' or 'python-pptx'") instead of letting ModuleNotFoundError
    through, so matching only "No module named" misses them.

    Restricted to the allowlist, so a genuine first-party breakage such as
    "cannot import name 'Completeness' from 'parrot.bots.database.models'"
    still fails loudly.
    """
    for token in re.findall(r"[A-Za-z_][A-Za-z0-9_.\-]*", msg):
        found = _is_optional(token)
        if found:
            return found
    return None


def _missing_optional(exc: BaseException) -> str | None:
    """Return the allowlisted module that made ``exc`` happen, if any.

    Walks the whole ``__cause__``/``__context__`` chain, because pytest wraps
    a test module's ImportError in a CollectError.
    """
    seen: set[int] = set()
    stack: list[BaseException | None] = [exc]
    while stack:
        e = stack.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        msg = str(e)

        candidates: list[str] = []
        if isinstance(e, ModuleNotFoundError) and e.name:
            candidates.append(e.name)
        candidates += _MISSING_RE.findall(msg)
        candidates += [f"{pkg}.{sym}" for sym, pkg in _CANNOT_IMPORT_RE.findall(msg)]

        for cand in candidates:
            found = _is_optional(cand)
            if found:
                return found

        if isinstance(e, ImportError):
            found = _scan_message(msg)
            if found:
                return found

        stack.extend((e.__cause__, e.__context__))
    return None


class _OptionalDependencyModule(pytest.Module):
    """A test module that skips itself when an optional dependency is absent.

    The check happens at *test-module import* time only. An earlier version
    hooked ``sys.meta_path`` instead, which was wrong: it also fired inside
    library code doing ``try: import x / except ImportError: <fallback>``,
    turning a graceful degradation into a skipped file and silently costing
    ~286 tests that had been passing.
    """

    def collect(self):  # noqa: D102
        try:
            return super().collect()
        except Exception as exc:  # noqa: BLE001 — re-raised unless allowlisted
            missing = _missing_optional(exc)
            if missing is None:
                raise
            _SKIPPED_OPTIONAL[missing] = _SKIPPED_OPTIONAL.get(missing, 0) + 1
            pytest.skip(
                f"optional dependency {missing!r} is not installed",
                allow_module_level=True,
            )


def pytest_pycollect_makemodule(module_path, parent):
    """Route every test module through the optional-dependency-aware collector."""
    return _OptionalDependencyModule.from_parent(parent, path=module_path)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_call(item):
    """Skip tests whose *body* imports a missing optional dependency.

    Some tests import lazily inside the test function, so the failure lands
    in the call phase rather than at collection or setup (57 `aiogram`, 14
    `xai-sdk`, 11 `anthropic` in the core job). A test that cannot run
    without the dependency is a skip, not a failure. Same allowlist.
    """
    outcome = yield
    excinfo = outcome.excinfo
    if excinfo is None or not isinstance(excinfo[1], Exception):
        return
    missing = _missing_optional(excinfo[1])
    if missing is None:
        return
    _SKIPPED_OPTIONAL[missing] = _SKIPPED_OPTIONAL.get(missing, 0) + 1
    outcome.force_exception(
        pytest.skip.Exception(
            f"optional dependency {missing!r} is not installed",
            _use_item_location=True,
        )
    )


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    """Skip tests whose *setup* trips over a missing optional dependency.

    The collector above only sees failures at test-module import time. A
    fixture that imports an optional module fails later, during setup, and
    surfaces as an ERROR rather than a collection error — 86 of them in the
    core job (`parrot.bots` -> `google.genai`, `claude_agent_sdk`,
    `microsoft_agents`). Same allowlist, same guarantee: anything not on it
    is re-raised untouched.
    """
    outcome = yield
    excinfo = outcome.excinfo
    if excinfo is None or not isinstance(excinfo[1], Exception):
        return
    missing = _missing_optional(excinfo[1])
    if missing is None:
        return
    _SKIPPED_OPTIONAL[missing] = _SKIPPED_OPTIONAL.get(missing, 0) + 1
    outcome.force_exception(
        pytest.skip.Exception(
            f"optional dependency {missing!r} is not installed",
            _use_item_location=True,
        )
    )


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """Make optional-dependency skips visible instead of silent."""
    if not _SKIPPED_OPTIONAL:
        return
    terminalreporter.section("skipped optional dependencies")
    for name, count in sorted(_SKIPPED_OPTIONAL.items(), key=lambda kv: -kv[1]):
        terminalreporter.write_line(f"  {name}: {count} module(s) skipped")
