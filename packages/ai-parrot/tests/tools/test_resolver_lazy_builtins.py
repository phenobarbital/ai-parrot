"""The toolkit resolver and the infographic toolkit must not load the A2UI catalog on import.

Building the resolver runs on every toolkit's tool generation (``effective_access`` → host check), so
importing the built-in toolkit classes there made every process (MCP servers, coding agents, any
agent with a toolkit) register the whole A2UI catalog. These checks run in a fresh interpreter,
because the test session's ``sys.modules`` already holds the catalog.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

from parrot.tools.resolver import ToolkitResolver, _builtin_toolkits


def _env() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": os.pathsep.join(os.path.abspath(p) for p in sys.path if p)}


def _run(code: str, cwd: Path) -> str:
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=cwd,
        env=_env(),
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip().splitlines()[-1]


def test_building_the_resolver_imports_no_builtin_toolkit(tmp_path: Path) -> None:
    code = (
        "import sys\n"
        "from parrot.tools.resolver import get_toolkit_resolver\n"
        "resolver = get_toolkit_resolver()\n"
        "resolver.is_host_class(object)\n"
        "resolver.registry_paths()\n"
        "print(sorted(m for m in ('parrot.tools.infographic_toolkit', 'parrot.outputs.a2ui.catalog')"
        " if m in sys.modules))"
    )
    assert _run(code, tmp_path) == "[]"


def test_builtin_resolves_lazily_on_first_use(tmp_path: Path) -> None:
    code = (
        "import sys\n"
        "from parrot.tools.resolver import get_toolkit_resolver\n"
        "cls = get_toolkit_resolver().resolve('infographic')\n"
        "print(cls.__module__ + '.' + cls.__qualname__)"
    )
    assert _run(code, tmp_path) == "parrot.tools.infographic_toolkit.InfographicToolkit"


def test_importing_infographic_toolkit_skips_the_recipe_subsystem(tmp_path: Path) -> None:
    code = (
        "import sys\n"
        "import parrot.tools.infographic_toolkit\n"
        "print(sorted(m for m in ('parrot.tools.infographic_recipes.freeze',"
        " 'parrot.tools.infographic_recipes.runner', 'parrot.outputs.a2ui.catalog.parrot')"
        " if m in sys.modules))"
    )
    assert _run(code, tmp_path) == "[]"


def test_builtin_paths_and_aliases_unchanged() -> None:
    resolver = ToolkitResolver()
    paths = resolver.registry_paths()
    for slug, dotted in _builtin_toolkits().items():
        assert paths[slug] == dotted
    assert paths["infographic"] == "parrot.tools.infographic_toolkit.InfographicToolkit"
    assert paths["dataset_manager"] == "parrot.tools.dataset_manager.tool.DatasetManager"
    assert resolver.canonical_slug("InfographicToolkit") == "infographic"
    assert resolver.canonical_slug("DatasetManager") == "dataset_manager"
    assert {e.source for e in resolver.entries() if e.slug in _builtin_toolkits()} == {"builtin"}


def test_catalog_registration_logs_one_summary_line(caplog) -> None:
    from parrot.outputs.a2ui.catalog import log_catalog_summary
    from parrot.outputs.a2ui.catalog.basic import BASIC_CATALOG_ID, basic_components, basic_functions

    with caplog.at_level(logging.DEBUG, logger="parrot.outputs.a2ui.catalog"):
        caplog.clear()  # drop the import-time summary, if this test imported the package first
        basic_components()  # idempotent re-registration of the 18 primitives
        basic_functions()  # ... and of the 14 functions
        assert caplog.records == [], [r.getMessage() for r in caplog.records]
        log_catalog_summary(BASIC_CATALOG_ID)
    assert len(caplog.records) == 1
    assert "18 components, 14 functions" in caplog.records[0].getMessage()
