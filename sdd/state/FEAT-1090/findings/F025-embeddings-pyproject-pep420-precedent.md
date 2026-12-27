---
id: F025
query_id: Q051
type: read
intent: "A PEP 420 satellite (layout precedent)."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-122]
---

# F025 — ai-parrot-embeddings: namespace satellite with version.py inside its owned subpackage

## Summary

`packages/ai-parrot-embeddings/pyproject.toml` contributes to the `parrot.*` namespace: `packages.find` uses `where = ["src"]`, `include = ["parrot*"]`, `namespaces = true`. Its version is dynamic from `parrot.embeddings.version.__version__`, i.e. a `version.py` inside the subpackage the satellite owns. It depends on plain `ai-parrot` (unpinned) and resolves it with `[tool.uv.sources] ai-parrot = { workspace = true }`. It declares no package-data, scripts or entry points.

## Citations

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 1-11
  symbol: `build-system and project`
  excerpt: |
    [build-system]
    requires = ["setuptools>=77.0.0", "wheel>=0.44.0"]
    build-backend = "setuptools.build_meta"
    
    [project]
    name = "ai-parrot-embeddings"
    dynamic = ["version"]

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 28-30
  symbol: `dependencies`
  excerpt: |
    dependencies = [
        "ai-parrot",
    ]

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 106-115
  symbol: `version, find, sources`
  excerpt: |
    [tool.setuptools.dynamic]
    version = {attr = "parrot.embeddings.version.__version__"}
    
    [tool.setuptools.packages.find]
    where = ["src"]
    include = ["parrot*"]
    namespaces = true
    
    [tool.uv.sources]
    ai-parrot = { workspace = true }

## Notes

- The version attribute is resolved by setuptools at build time by importing/parsing `parrot.embeddings.version` from the satellite's own `src/`.
- This satellite ships code only; the `parrot.sdd` package additionally needs the 18 package-data patterns now declared in the core pyproject (FC-119).
- CLAUDE.md states the satellite rule "their `src/parrot/` has no `__init__.py`, only the subpackage they exclusively own does"; the directory itself was not listed in this lane.
- [cross-lane: type=glob, intent=confirm packages/ai-parrot/src/parrot/__init__.py exists or not, since a regular parrot/__init__.py in core decides how a second distribution can add parrot.sdd]
