---
id: F024
query_id: Q050
type: read
intent: "A non ai-parrot-* package with its own version (naming and layout precedent)."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-121]
---

# F024 — parrot-formdesigner: a parrot-* dist with its own top-level import name and version.py

## Summary

`packages/parrot-formdesigner/pyproject.toml` is the existing distribution not named `ai-parrot-*`. It uses setuptools, `dynamic = ["version"]` from `parrot_formdesigner.version.__version__`, and `packages.find` with `include = ["parrot_formdesigner*"]` — a regular top-level package, not a `parrot.*` namespace contribution. It does not depend on `ai-parrot`; that is an optional extra (`ai-parrot>=3.1.3`). It has no `[tool.uv.sources]` table and no `[project.scripts]`.

## Citations

- path: `packages/parrot-formdesigner/pyproject.toml`
  lines: 1-11
  symbol: `build-system and project`
  excerpt: |
    [build-system]
    requires = [
        "setuptools>=77.0.0",
        "wheel>=0.44.0"
    ]
    build-backend = "setuptools.build_meta"
    
    [project]
    name = "parrot-formdesigner"
    dynamic = ["version"]

- path: `packages/parrot-formdesigner/pyproject.toml`
  lines: 33-51
  symbol: `dependencies`
  excerpt: |
        "pydantic>=2.0",
        "aiohttp>=3.9",
        "click>=8.1.7",  # FEAT-650: standalone CLI and lazy parrot command

- path: `packages/parrot-formdesigner/pyproject.toml`
  lines: 53-61
  symbol: `ai-parrot extra`
  excerpt: |
    [project.optional-dependencies]
    ai-parrot = [
        "ai-parrot>=3.1.3",
    ]

- path: `packages/parrot-formdesigner/pyproject.toml`
  lines: 80-93
  symbol: `version, find, package-data`
  excerpt: |
    [tool.setuptools.dynamic]
    version = {attr = "parrot_formdesigner.version.__version__"}
    
    [tool.setuptools.packages.find]
    where = ["src"]
    include = ["parrot_formdesigner*"]
    
    [tool.setuptools.package-data]
    "parrot_formdesigner" = ["py.typed"]
    "parrot_formdesigner.renderers" = ["templates/*.j2"]

## Notes

- Its CLI reaches `parrot` through the core-side table row `"formdesigner": "parrot_formdesigner.cli"` plus an install hint (FC-103), not through an entry point.
- It is registered for release in `scripts/release.py` (FC-123) and has its own build job (FC-124).
- It is a precedent for the name shape `parrot-<x>` and for an independent version file, but not for a PEP 420 `parrot.*` layout (see FC-122 for that).
