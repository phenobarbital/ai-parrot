---
id: F023
query_id: Q049
type: read
intent: "Workspace declaration and sources."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-120]
---

# F023 — Workspace root: members by glob, dependencies and uv sources listed by hand, plus a [tool.parrot.sdd] table

## Summary

The root `pyproject.toml` declares `[tool.uv.workspace] members = ["packages/*"]`, so a new `packages/parrot-sdd/` directory becomes a member without an edit. Installation into the shared environment is a separate matter: `[project].dependencies` lists ten distributions by name and `[tool.uv.sources]` lists thirteen `{ workspace = true }` rows by hand. The file also holds `[tool.parrot.sdd]` (sandbox settings read from the primary checkout) and `[tool.parrot.worktree]` (native build groups keyed on `packages/ai-parrot/src/parrot/**`).

## Citations

- path: `pyproject.toml`
  lines: 8-26
  symbol: `[project]`
  excerpt: |
    name = "ai-parrot-workspace"
    version = "0.0.0"
    dependencies = [
        "ai-parrot",
        "ai-parrot-tools",
        "ai-parrot-loaders",
        "ai-parrot-embeddings",

- path: `pyproject.toml`
  lines: 59-60
  symbol: `[tool.uv.workspace]`
  excerpt: |
    [tool.uv.workspace]
    members = ["packages/*"]

- path: `pyproject.toml`
  lines: 241-254
  symbol: `[tool.uv.sources]`
  excerpt: |
    [tool.uv.sources]
    ai-parrot = { workspace = true }
    ai-parrot-tools = { workspace = true }
    ai-parrot-loaders = { workspace = true }
    ai-parrot-embeddings = { workspace = true }

- path: `pyproject.toml`
  lines: 304-315
  symbol: `[tool.parrot.sdd]`
  excerpt: |
    [tool.parrot.sdd]
    sandbox = "required"
    sandbox_allowed_domains = ["api.github.com"]
    sandbox_codex_review = true
    gh_token = true
    sandbox_extra_write_paths = ["/tmp/navigator"]

- path: `pyproject.toml`
  lines: 317-330
  symbol: `[tool.parrot.worktree]`
  excerpt: |
    [[tool.parrot.worktree.native_group]]
    name = "cython-core"
    copy_globs = ["packages/ai-parrot/src/parrot/**/*.so"]
    pair_sources = ["packages/ai-parrot/src/parrot/**/*.pyx"]
    abi_scoped = true
    autobuild = true
    build = ["{python}", "setup.py", "build_ext", "--inplace"]

## Notes

- Root dependencies (13-26): `ai-parrot`, `ai-parrot-tools`, `ai-parrot-loaders`, `ai-parrot-embeddings`, `ai-parrot-visualizations`, `ai-parrot-pipelines`, `ai-parrot-integrations`, `ai-parrot-server`, `ai-parrot-advisors`, `ai-parrot-squawk`, `navrules`, `google-genai==3.6.1`.
- `parrot-formdesigner` is a workspace member by glob but appears in neither the root dependencies nor root `[tool.uv.sources]` in the lines read (1-72, 232-262, 300-330); the dev dependency group (62 onward) was read only to line 72, so it could be listed there.
- `[tool.parrot.sdd]` is SDD configuration that lives in the consumer repository's root pyproject, independent of which distribution ships the reader.
- Lines 73-231 and 263-299, 331-346 were not read.
