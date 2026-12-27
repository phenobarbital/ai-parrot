---
id: F044
query_id: Q005
type: wiki_query
intent: "Orient: how an earlier satellite was split out of core (pattern to copy)."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 2470
parent_id: null
depth: 0
lane_ids: [FW-005]
---

# F044 — How `ai-parrot-embeddings` (FEAT-201) and later satellites were split out

## Summary

FEAT-201 moved concrete backends to `packages/ai-parrot-embeddings` as pure PEP 420: the satellite ships no `__init__.py` at any namespace level (`parrot/`, `parrot/embeddings/`, `parrot/stores/`, `parrot/rerankers/`), import paths are unchanged, and users must install the satellite alongside `ai-parrot`. Its `pyproject.toml` uses setuptools `packages.find` with `namespaces = true`, depends on `ai-parrot` (workspace source) and takes its version from a module inside the satellite. Two tests lock the layout (source tree and built wheel). In every recorded split the moved directory was a namespace level where core kept the `__init__.py` (base classes stayed in core); FEAT-203 documents that host `parrot.*` `__init__.py` files use `pkgutil.extend_path` plus lazy `__getattr__`, and it moved a console script (`parrot-fs`) into the satellite's `[project.scripts]`. FEAT-523 added entry-point discovery (`parrot.clients` group) so core names no provider.

## Citations

- path: `wiki/migration/feat-201-ai-parrot-embeddings.md`
  lines: 13-24
  symbol: "What changed"
  excerpt: |
    The concrete backends for embeddings, vector stores, and rerankers moved
    from the `ai-parrot` core distribution to a new sibling package
    `ai-parrot-embeddings`.
    **Import paths are unchanged** — ... but you must now install the satellite alongside `ai-parrot`.
    The move uses **PEP 420 implicit namespace packages**: the satellite ships
    no `__init__.py` at the namespace levels, so Python merges both distributions'
    directories automatically.

- path: `wiki/migration/feat-201-ai-parrot-embeddings.md`
  lines: 28-35
  symbol: "Install command mapping"
  excerpt: |
    | `pip install ai-parrot[embeddings]` | `pip install ai-parrot ai-parrot-embeddings[huggingface,faiss,pgvector,chroma]` |
    | `pip install ai-parrot[all]` | `pip install ai-parrot[all]` (unchanged — meta-extra now reaches satellite) |

- path: `wiki/migration/feat-201-ai-parrot-embeddings.md`
  lines: 43-57
  symbol: "What did NOT change"
  excerpt: |
    - `parrot.embeddings.EmbeddingRegistry` and the `supported_embeddings` dispatch map.
    - `parrot.stores.AbstractStore`, `supported_stores`, and all shared types ...
    - `parrot.rerankers.{AbstractReranker, create_reranker}` and the lazy `__getattr__` resolution.
    - `parrot.embeddings.{base, registry, catalog, matryoshka, processor}` — base classes and catalog stay in core.

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 28-115
  symbol: packaging tables (wiki id `file:packages/ai-parrot-embeddings/pyproject.toml`)
  excerpt: |
    dependencies = [
        "ai-parrot",
    ]
    [tool.setuptools.dynamic]
    version = {attr = "parrot.embeddings.version.__version__"}
    [tool.setuptools.packages.find]
    where = ["src"]
    include = ["parrot*"]
    namespaces = true
    [tool.uv.sources]
    ai-parrot = { workspace = true }

- path: `packages/ai-parrot-embeddings/tests/test_wheel_layout.py`
  lines: 11-44
  symbol: `FORBIDDEN_INIT_PATHS`, `TestWheelHasNoInitAtNamespaceLevels` (wiki id `file:packages/ai-parrot-embeddings/tests/test_wheel_layout.py`, score=1.00)
  excerpt: |
    FORBIDDEN_INIT_PATHS = [
        "parrot/__init__.py",
        "parrot/embeddings/__init__.py",
        "parrot/stores/__init__.py",
        "parrot/rerankers/__init__.py",
    ]
    class TestWheelHasNoInitAtNamespaceLevels:
        """U3: pure PEP 420 — no __init__.py at the four namespace levels."""

- path: `packages/ai-parrot-embeddings/tests/test_scaffold.py`
  lines: 8-36
  symbol: `test_no_init_at_namespace_levels`, `test_parrot_resolves_to_host` (wiki id `file:packages/ai-parrot-embeddings/tests/test_scaffold.py`, score=1.00 on the follow-up query)
  excerpt: |
    assert 'name = "ai-parrot-embeddings"' in text
    assert "namespaces = true" in text
    assert 'include = ["parrot*"]' in text
    def test_parrot_resolves_to_host():
        """The host owns parrot.__init__; satellite does not shadow it."""
        import parrot
        assert "ai-parrot/src/parrot/__init__.py" in parro...

- path: `sdd/tasks/completed/TASK-1365-package-scaffold.md`
  lines: 14-36
  symbol: FEAT-203 scaffold "following the FEAT-201 precedent" (wiki score=0.81)
  excerpt: |
    - Create `packages/ai-parrot-server/pyproject.toml` with:
      - `name = "ai-parrot-server"`, `dependencies = ["ai-parrot"]`
      - `[tool.setuptools.packages.find]` with `where = ["src"]`, `include = ["parrot*"]`, `namespaces = true`
      - `[tool.uv.sources] ai-parrot = { workspace = true }`
      - Dynamic version via `parrot.handlers.version`
    - Create empty namespace dirs with `.gitkeep` (NO `__init__.py`): ...
    - Verify `uv sync --all-packages` works

- path: `wiki/migration/feat-203-ai-parrot-server.md`
  lines: 94-96
  symbol: host-side namespace merging
  excerpt: |
    The host `parrot.*` `__init__.py` files use `pkgutil.extend_path` for namespace
    merging and lazy `__getattr__` patterns so these imports resolve from the satellite
    when installed.

- path: `wiki/migration/feat-203-ai-parrot-server.md`
  lines: 157-165
  symbol: "parrot-fs CLI entry point"
  excerpt: |
    The `parrot-fs` command-line tool (autonomous filesystem transport) moved to
    the satellite's `[project.scripts]`:
    # Before: installed with ai-parrot
    # After: install ai-parrot-server to get parrot-fs
    pip install ai-parrot-server

- path: `wiki/migration/feat-523-llm-client-satellites.md`
  lines: 41-52
  symbol: entry-point discovery
  excerpt: |
    `LLMFactory` no longer knows about any provider by name. Each satellite
    declares a `[project.entry-points."parrot.clients"]` table mapping its
    provider key(s) to its client class; `LLMFactory._discover()` reads
    `importlib.metadata.entry_points(group="parrot.clients")` to populate
    `SUPPORTED_CLIENTS` lazily, on first use — with zero satellites
    installed, `LLMFactory.list_providers()` returns `{}` ...

- path: `sdd/state/FEAT-200/source.md`
  lines: 20-25
  symbol: FEAT-200 decisions (wiki score=0.81)
  excerpt: |
    - **Discovery**: PEP 420 + extend_path(). No entry-points.
    - **Phasing**: Big-bang single PR.
    - **Namespace**: `parrot.outputs.formats` via PEP 420 (not `parrot_visualizations`).

- path: `wiki/integrations/migration/feat-202-ai-parrot-integrations.md`
  lines: 182-185
  symbol: unchanged import paths
  excerpt: |
    - `parrot.integrations.IntegrationBotManager` — unchanged (resolves via PEP 420)
    - `parrot.voice.*` import paths — unchanged (resolves via PEP 420)

- path: `packages/ai-parrot-server/tests/test_wheel_layout.py`
  lines: n/a (named in the release.yml wiki page, release.yml file line ~356)
  symbol: `TestWheelContainsAdminUI` (package-data wheel check of a satellite)
  excerpt: |
    uv run pytest -m wheel_build packages/ai-parrot-server/tests/test_wheel_layout.py -q --tb=short

- path: `packages/ai-parrot-server/src/parrot/server/ui/dist/index.html`
  lines: n/a (named in the release.yml wiki page, release.yml file line ~343)
  symbol: built UI asset required before the server wheel build
  excerpt: |
    run: test -f packages/ai-parrot-server/src/parrot/server/ui/dist/index.html

- path: `packages/ai-parrot/src/parrot/sdd/__init__.py`
  lines: 1-5
  symbol: docstring-only package init (see FW-001)
  excerpt: |
    Intentionally import-free: keep this file docstring-only.

## Notes

- What the record says about whole subpackages: FEAT-201 moved only leaf modules under levels where core keeps the `__init__.py`. FEAT-203 is the recorded case closer to a whole-subpackage move: its scaffold task lists `src/parrot/mcp/`, `a2a/`, `handlers/`, `manager/`, `services/`, `scheduler/`, `autonomous/` as namespace dirs created with no `__init__.py`, takes the dynamic version from `parrot.handlers.version`, and its migration page says the host `__init__.py` files use `pkgutil.extend_path` and lazy `__getattr__`. The same satellite ships non-Python package data: the release.yml page (FW-004) shows `build-server` checking `packages/ai-parrot-server/src/parrot/server/ui/dist/index.html` and running `packages/ai-parrot-server/tests/test_wheel_layout.py` with `-m wheel_build`. For `parrot/sdd`, core's `parrot/sdd/__init__.py` exists today and is docstring-only (FW-001). The wiki does not state which of the two forms (satellite-owned `__init__.py` vs. bare namespace level) each FEAT-203 subpackage ended with.
- Recorded packaging constraints: satellite tests assert no `parrot/__init__.py` in the wheel and that `import parrot` resolves to the host; dynamic version must point at a module inside the satellite; `[tool.uv.workspace] members = ["packages/*"]` auto-includes a new package (TASK-1365 contract).
- Recorded precedent for a moved console script: `parrot-fs` went to the satellite's `[project.scripts]` (core `pyproject.toml` keeps the comment "parrot-fs moved to ai-parrot-server in FEAT-203", see FW-003). No precedent of a satellite hooking into the core `parrot` console script was found.
- Editable-install gotcha recorded in the project instructions and user memory (not a wiki page): the shared venv is editable-installed against the main checkout, and `uv sync` inside a worktree repoints its `.pth`. `wiki/migration/feat-203-ai-parrot-server.md` line 177 records `uv sync --all-packages` as the command that installs core and a satellite in editable mode.
- The migration doc links the FEAT-201 spec/proposal (`sdd/specs/ai-parrot-embeddings.spec.md`, `sdd/proposals/ai-parrot-embeddings.proposal.md`) — not opened (outside wiki/ and docs/ budget).
- [cross-lane: type=git_log, intent=FEAT-201 commits (TASK-1333..1338): files touched in root pyproject.toml, core pyproject extras, release.yml build-embeddings job, CI — the concrete checklist of a satellite split]
- [cross-lane: type=read, intent=packages/ai-parrot/src/parrot/__init__.py — whether it calls pkgutil.extend_path (required for a satellite to add parrot.sdd next to a regular core parrot package)]
- [cross-lane: type=grep, intent=how other satellites ship non-Python package data (ai-parrot-server ui/dist, package-data tables) under namespaces = true]
