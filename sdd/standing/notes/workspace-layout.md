---
id: workspace-layout
section: "Repository layout"
source: "human"
applies_to: []
rule: "Keep distributions under packages and merge satellite packages into the parrot namespace."
---
- uv **workspace**: every distribution lives under `packages/<dist>/src/`. There is **no** `parrot/` directory at the repo root.
- Core source root: `packages/ai-parrot/src/parrot/`. Satellite packages merge into the same `parrot.*` namespace (PEP 420).
