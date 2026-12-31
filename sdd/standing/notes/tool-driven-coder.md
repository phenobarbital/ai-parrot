---
id: tool-driven-coder
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "No shell in tool-driven seats: no source, cd, pipes or >; call pytest, ruff, python, uv directly; no local .venv."
---
**Tool-driven coder without a shell** (dev-loop in-process seats): there is no shell — never try `source`, `cd`, pipes or `>`. Call the allowlisted binaries directly (`pytest`, `ruff`, `python`, `uv`); the host resolves them on its `PATH`. Do not create or look for a `.venv` inside your worktree — it is a bare git worktree.
