---
id: formatters
section: "Forbidden — and what to use instead"
source: "human"
applies_to: []
rule: "No isort or prettier step: black formats the code and ruff lints it."
---
`isort`, `prettier`: nothing — no import-sorting step exists; `black` formats, `ruff` lints. `ruff check` enforces the import bans (rule TID251); a banned import fails the task at the merge gate.
