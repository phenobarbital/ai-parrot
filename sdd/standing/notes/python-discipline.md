---
id: python-discipline
section: "Python"
source: "human"
applies_to: ["**/*.py"]
rule: "Use environment variables for secrets, deliver complete files, and keep changes within task scope."
---
- Secrets come only from environment variables — never in code or committed files.
- Complete, working files: no `TODO`, no stubs, no "existing code here" placeholders.
- Minimal, focused diffs: touch only the files your task lists; never refactor outside scope.
