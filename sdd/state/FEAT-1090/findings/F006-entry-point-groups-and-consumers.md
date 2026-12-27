---
id: F006
query_id: Q015
type: grep
intent: "Existing entry-point consumers and declared groups in core (pattern for the seams)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-006, FC-119]
---

# F006 — Entry-point groups declared and consumed in the workspace

## Summary

60 matching lines under `packages`. Three entry-point groups exist: `parrot.clients` (declared by the 16 `ai-parrot-client-*` distributions matched, consumed by `parrot/clients/factory.py`), `parrot.migrations` (declared by core and ai-parrot-server, consumed by `parrot/migrations/catalog.py`) and `navigator_session.vault_targets` (declared by core and ai-parrot-server, consumed outside this repo). Core's own `[project.scripts]` declares four console scripts, all pointing into `parrot.launcher` or `parrot.knowledge`; there is no entry-point group for CLI sub-commands — `parrot sdd` is reached through a hard-coded module-path dispatch table in `parrot/cli/__init__.py` that already lists modules shipped by other distributions.

`packages/ai-parrot/pyproject.toml` names SDD in exactly one functional place: the `[tool.setuptools.package-data]` entry `"parrot.sdd"` (lines 1038-1057), 18 glob patterns covering `_assets/**` and `techwiki/templates/*`. The Python modules ship implicitly through `packages.find` (`where = ["src"]`, `include = ["parrot*"]`, `namespaces = true`). The `parrot` console script points at `parrot.launcher:main_parrot`. Core already declares two entry-point groups (`navigator_session.vault_targets`, `parrot.migrations`); none concerns CLI commands or SDD. No extra or dependency in the lines read mentions SDD.

## Citations

- path: `packages/ai-parrot/pyproject.toml`
  lines: 213-220
  symbol: `[project.scripts]`
  excerpt: |
    [project.scripts]
    parrot = "parrot.launcher:main_parrot"
    # GraphIndex CLI — build an interactive knowledge graph from a code repo.
    parrot-graphindex = "parrot.knowledge.graphindex.cli:main"
    # LLM Wiki CLI — machine-first codebase KB for coding assistants (FEAT-260).
    wikitoolkit = "parrot.launcher:main_wikitoolkit"
    # Bookstore CLI — personal indexed book library over PageIndex trees.
    bookstore = "parrot.launcher:main_bookstore"

- path: `packages/ai-parrot/pyproject.toml`
  lines: 966-973
  symbol: core entry-point groups
  excerpt: |
    [project.entry-points."navigator_session.vault_targets"]
    parrot_user_credentials = "parrot.vault_targets:user_credentials_factory"
    ...
    [project.entry-points."parrot.migrations"]
    bots = "parrot.migrations.providers:bots_set"

- path: `packages/ai-parrot/src/parrot/clients/factory.py`
  lines: 7, 146
  symbol: `parrot.clients` consumer
  excerpt: |
    (``importlib.metadata.entry_points(group="parrot.clients")``): each
        for ep in importlib_metadata.entry_points(group="parrot.clients"):

- path: `packages/ai-parrot/src/parrot/migrations/catalog.py`
  lines: 27-37
  symbol: `_entry_points`
  excerpt: |
    def _entry_points() -> tuple[metadata.EntryPoint, ...]:
        discovered = metadata.entry_points()
        discovered = sorted(_entry_points(), key=lambda entry_point: entry_point.name)

- path: `packages/ai-parrot-server/pyproject.toml`
  lines: 113, 118
  symbol: satellite declaring both groups
  excerpt: |
    [project.entry-points."navigator_session.vault_targets"]
    [project.entry-points."parrot.migrations"]

- path: `packages/ai-parrot-client-anthropic/pyproject.toml`
  lines: 29
  symbol: `parrot.clients` declaration (same header in every `ai-parrot-client-*` pyproject)
  excerpt: |
    [project.entry-points."parrot.clients"]

- path: `packages/ai-parrot-client-anthropic/tests/unit/test_entry_points.py`
  lines: 11
  symbol: per-distribution entry-point test pattern
  excerpt: |
    eps = {e.name: e for e in entry_points(group="parrot.clients")}

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 182-200
  symbol: CLI sub-command dispatch table (module-path strings, not entry points)
  excerpt: |
    "self": "parrot.self_.cli",
    # FEAT-650 — FormDesigner dialect tools, ships in parrot-formdesigner.
    "formdesigner": "parrot_formdesigner.cli",
    # FEAT-633 — SDD flow installer (parrot sdd install|uninstall|status|run).
    "sdd": "parrot.sdd.cli",
    # FEAT-601 — Procedure Graph manuals CLI, ships in ai-parrot-tools.
    "manuals": "parrot_tools.procedures.cli",
    # FEAT-581 — Deterministic E2E gate, ships in ai-parrot-server.
    "e2e": "parrot.e2e.cli",

- path: `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py`
  lines: 23
  symbol: comment pointing at the `parrot.clients` table
  excerpt: |
    #: See ``[project.entry-points."parrot.clients"]`` in that package's pyproject.toml.

- path: `packages/ai-parrot/pyproject.toml`
  lines: 966-973
  symbol: `entry points`
  excerpt: |
    [project.entry-points."navigator_session.vault_targets"]
    parrot_user_credentials = "parrot.vault_targets:user_credentials_factory"
    
    [project.entry-points."parrot.migrations"]
    bots = "parrot.migrations.providers:bots_set"

- path: `packages/ai-parrot/pyproject.toml`
  lines: 993-1010
  symbol: `[tool.uv.sources]`
  excerpt: |
    [tool.uv.sources]
    ai-parrot-loaders = { workspace = true }
    ai-parrot-client-openai = { workspace = true }

- path: `packages/ai-parrot/pyproject.toml`
  lines: 1012-1018
  symbol: `dynamic version and packages.find`
  excerpt: |
    [tool.setuptools.dynamic]
    version = {attr = "parrot.version.__version__"}
    
    [tool.setuptools.packages.find]
    where = ["src"]
    include = ["parrot*"]
    namespaces = true

- path: `packages/ai-parrot/pyproject.toml`
  lines: 1033-1034
  symbol: `parrot.flows data`
  excerpt: |
    # FEAT-553: coder rule files read via importlib.resources by parrot.flows.conventions.
    "parrot.flows" = ["_rules_data/*.md"]

- path: `packages/ai-parrot/pyproject.toml`
  lines: 1035-1057
  symbol: `parrot.sdd package-data`
  excerpt: |
    # FEAT-633: packaged SDD flow assets deployed by `parrot sdd install`, read via importlib.resources.
    # Explicit per-subdir patterns (one per _assets/ subtree); test_check_asset_sync asserts they cover
    # every manifest entry, so a new subtree fails CI instead of silently missing from the wheel.
    "parrot.sdd" = [
        "_assets/manifest.json",
        "_assets/claude/commands/*.md",
        "_assets/claude/agents/*.md",
        "_assets/claude/hooks/*.sh",

- path: `packages/ai-parrot/pyproject.toml`
  lines: 1055-1058
  symbol: `techwiki templates and dev_loop data`
  excerpt: |
        "techwiki/templates/*.j2",
        "techwiki/templates/*.md.j2",
    ]
    "parrot.flows.dev_loop" = ["_subagent_data/*.md"]

- path: `packages/ai-parrot/pyproject.toml`
  lines: 951-956
  symbol: `all extra`
  excerpt: |
    all = [
        "ai-parrot[agents,images,llms,integrations,db,bigquery,pdf,ocr,audio,finance,reddit,mcp,charts,docling,visualizations,rust,msgraph,gdrive]",
        "ai-parrot-embeddings[all]",
        "ai-parrot-integrations[all]",
        "ai-parrot-server[all]",
    ]

## Notes

- The dispatch table already names CLIs owned by other distributions (`parrot_formdesigner.cli`, `parrot_tools.procedures.cli`, `parrot_tools.jira_cli`, `parrot.e2e.cli`); how a missing module is reported to the user was not read (lines above 180 of `cli/__init__.py`).
- Tests that pin entry-point declarations by reading pyproject files: `packages/ai-parrot/tests/docs/test_getting_started_claims.py:132-178`, `packages/ai-parrot/tests/security/test_vault_targets.py:164`, `packages/ai-parrot-server/tests/migrations/test_packaging.py:74`.
- `packages/ai-parrot-visualizations/README.md:61` states its namespace merge works "without requiring entry-points" — a PEP 420 satellite precedent without an entry-point seam.

- Full pattern list at 1039-1056: `_assets/manifest.json`, `_assets/claude/{commands,agents,rules}/*.md`, `_assets/claude/hooks/*.sh`, `_assets/claude/skills/*/SKILL.md`, `_assets/agents/skills/*/SKILL.md`, `_assets/agents/agents/*/agent.md`, `_assets/agent/workflows/*.md`, `_assets/codex/agents/*.toml`, `_assets/sdd/sdd_templates/*`, `_assets/sdd/{WORKFLOW,CONVENTIONS,CODEX,AGY}.md`, `_assets/sdd/procedures/*.yaml`, `techwiki/templates/*.j2`, `techwiki/templates/*.md.j2`.
- The comment at 1036-1037 says a test (`test_check_asset_sync`) asserts these patterns cover every manifest entry; that test reads this file's block, so its location is an assumption baked into a test.
- `include = ["parrot*"]` with `namespaces = true` means the core wheel picks up whatever sits under `packages/ai-parrot/src/parrot/`; moving the `sdd/` directory out of that tree is what removes it from the core wheel — no exclude line exists today.
- Only lines 196-228 and 936-1062 were read; lines 1063-1144 (pytest markers, line 1128 mentions the sdd-coder task-tier gate) and the extras between 228 and 936 were not.
