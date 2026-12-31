---
id: worktree-imports
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "Worktrees: the shared editable venv imports the main checkout, so prefix PYTHONPATH=packages/<dist>/src; never uv sync."
---
**Worktrees**: the shared `.venv` is editable-installed against the **main checkout**, so a bare `pytest` inside a worktree imports the wrong branch — prefix with `PYTHONPATH=packages/<dist>/src` (one entry per changed package). Never `uv sync` inside a worktree: it repoints the shared venv's `.pth` and breaks `import parrot` for every session once the worktree is removed.
