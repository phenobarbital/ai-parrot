---
id: F029
query_id: Q055
type: read
intent: "Lint ban mechanism."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-126]
---

# F029 — ruff.toml: TID251 banned-api is repo-wide by top-level name; exceptions are per-file paths

## Summary

Import bans are enforced by ruff rule `TID251` through `[lint.flake8-tidy-imports.banned-api]`, one entry per module name with a `.msg`. A comment says banned-api has no globs and each top-level name needs its own entry. The table applies to every linted file; the only exception mechanism in use is `[lint.per-file-ignores]` with explicit file paths (22 grandfathered files, under a "NEVER add a file to this list" comment). The file also keeps a hand-written `src` list of `packages/<dist>/src` directories and still excludes the legacy `.claude/worktrees` path.

## Citations

- path: `ruff.toml`
  lines: 84-92
  symbol: `src list (tail)`
  excerpt: |
        "packages/ai-parrot-loaders/src",
        "packages/ai-parrot-openlit-bridge/src",
        "packages/ai-parrot-pipelines/src",
        "packages/ai-parrot-server/src",
        "packages/ai-parrot-tools/src",
        "packages/ai-parrot-visualizations/src",
        "packages/navrules/src",
        "packages/parrot-formdesigner/src",
    ]

- path: `ruff.toml`
  lines: 94-105
  symbol: `extend-exclude`
  excerpt: |
    extend-exclude = [
        "artifacts",
        "*.ipynb",
        ".claude/worktrees",
    ]

- path: `ruff.toml`
  lines: 113
  symbol: `select`
  excerpt: |
    select = ["E4", "E7", "E9", "F", "TID251", "B", "ASYNC", "PIE", "C4", "LOG"]

- path: `ruff.toml`
  lines: 123-136
  symbol: `banned-api`
  excerpt: |
    # FEAT-553: forbidden modules (TID251). Substitutes are named in .agent/rules/codebase-conventions.md.
    # One entry per top-level name — banned-api has no globs, so `langchain` does NOT cover `langchain_core`.
    [lint.flake8-tidy-imports.banned-api]
    "requests".msg            = "Use aiohttp (parrot.interfaces.http) — requests is synchronous and banned."
    "httpx".msg               = "Use aiohttp — httpx is banned in this repository."
    "sidemantic".msg          = "Removed dependency: do not import sidemantic anywhere."

- path: `ruff.toml`
  lines: 138-149
  symbol: `per-file-ignores (general)`
  excerpt: |
    [lint.per-file-ignores]
    "**/__init__.py" = ["F401", "F403", "F405"]
    "**/tests/**/*.py" = ["F401", "F811", "F841", "B011", "B017", "ASYNC230", "ASYNC240"]
    "**/conftest.py" = ["F401", "F403"]

- path: `ruff.toml`
  lines: 154-157
  symbol: `grandfather list`
  excerpt: |
    # FEAT-553: files that imported a banned module BEFORE the ban (17, measured 2026-09-12).
    # Grandfathered so the rule bites only new code. NEVER add a file to this list.
    "packages/ai-parrot/src/parrot/flows/dev_loop/replication.py" = ["TID251"]
    "packages/ai-parrot/src/parrot/interfaces/http.py" = ["TID251"]

## Notes

- Every existing ban targets a third-party top-level module. No existing entry bans a first-party dotted submodule such as `parrot.sdd`, and none is scoped to a directory; a rule that should bite only under `packages/ai-parrot/src/` while leaving the SDD distribution and tests free has no precedent in this file.
- `per-file-ignores` keys here are both globs (`**/tests/**/*.py`) and exact paths, so path-scoped exemption is syntactically available.
- TID251 matches static `import` / `from ... import` statements; the dynamic forms core uses to reach SDD — `importlib.import_module` with a string (FC-103), `files("parrot.sdd")` (FC-107, FC-108), `python -m parrot.sdd.scripts.x` argv lists (FC-106) — are strings, not imports.
- Lines 1-83 (including the head of the `src` list) were not read.
