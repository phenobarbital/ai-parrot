---
id: validation-tools
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "Before commit: black at line length 120, ruff check as the lint gate, pytest with pytest-asyncio for the task tests."
---
Common: `black` (line-length 120) formats; `ruff check` is the lint gate; tests use `pytest` + `pytest-asyncio`; run your task's tests before committing.
