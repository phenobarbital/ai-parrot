---
id: interactive-shell
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "Interactive shell: source .venv/bin/activate first, then uv, pytest, ruff check and black."
---
**Interactive shell** (humans, Claude Code, codex, agy): `source .venv/bin/activate` first; then `uv add` / `uv pip`, `pytest`, `ruff check`, `black`. Never run `python`/`uv`/`pip` outside the venv.
