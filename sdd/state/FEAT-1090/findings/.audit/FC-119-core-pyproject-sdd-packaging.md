---
id: FC-119
query_id: Q048
type: read
intent: "Core packaging: scripts, extras, entry points, package-data."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-119 — Core pyproject: parrot.sdd ships through namespace find + an explicit package-data block

## Summary

`packages/ai-parrot/pyproject.toml` names SDD in exactly one functional place: the `[tool.setuptools.package-data]` entry `"parrot.sdd"` (lines 1038-1057), 18 glob patterns covering `_assets/**` and `techwiki/templates/*`. The Python modules ship implicitly through `packages.find` (`where = ["src"]`, `include = ["parrot*"]`, `namespaces = true`). The `parrot` console script points at `parrot.launcher:main_parrot`. Core already declares two entry-point groups (`navigator_session.vault_targets`, `parrot.migrations`); none concerns CLI commands or SDD. No extra or dependency in the lines read mentions SDD.

## Citations

- path: `packages/ai-parrot/pyproject.toml`
  lines: 213-220
  symbol: `[project.scripts]`
  excerpt: |
    [project.scripts]
    parrot = "parrot.launcher:main_parrot"
    parrot-graphindex = "parrot.knowledge.graphindex.cli:main"
    wikitoolkit = "parrot.launcher:main_wikitoolkit"
    bookstore = "parrot.launcher:main_bookstore"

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

- Full pattern list at 1039-1056: `_assets/manifest.json`, `_assets/claude/{commands,agents,rules}/*.md`, `_assets/claude/hooks/*.sh`, `_assets/claude/skills/*/SKILL.md`, `_assets/agents/skills/*/SKILL.md`, `_assets/agents/agents/*/agent.md`, `_assets/agent/workflows/*.md`, `_assets/codex/agents/*.toml`, `_assets/sdd/sdd_templates/*`, `_assets/sdd/{WORKFLOW,CONVENTIONS,CODEX,AGY}.md`, `_assets/sdd/procedures/*.yaml`, `techwiki/templates/*.j2`, `techwiki/templates/*.md.j2`.
- The comment at 1036-1037 says a test (`test_check_asset_sync`) asserts these patterns cover every manifest entry; that test reads this file's block, so its location is an assumption baked into a test.
- `include = ["parrot*"]` with `namespaces = true` means the core wheel picks up whatever sits under `packages/ai-parrot/src/parrot/`; moving the `sdd/` directory out of that tree is what removes it from the core wheel — no exclude line exists today.
- Only lines 196-228 and 936-1062 were read; lines 1063-1144 (pytest markers, line 1128 mentions the sdd-coder task-tier gate) and the extras between 228 and 936 were not.
