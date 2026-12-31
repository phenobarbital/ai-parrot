---
id: dependency-tools
section: "Forbidden — and what to use instead"
source: "human"
applies_to: []
rule: "Never use pip, poetry or requirements.txt; use uv add / uv pip and dependencies in pyproject.toml."
---
`pip`, `poetry`, `requirements.txt` are forbidden. Use `uv add` / `uv pip`, with dependencies in `pyproject.toml`.
