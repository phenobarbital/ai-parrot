---
id: reuse-infrastructure
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "Use asyncdb for databases and navigator-eventbus for events."
---
Database access and drivers: `asyncdb`.

Events and pub/sub between components: `navigator-eventbus`.
