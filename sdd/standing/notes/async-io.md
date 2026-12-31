---
id: async-io
section: "Stack"
source: "adr:ADR-SEED-0003"
applies_to: []
rule: "Keep I/O async and never block the event loop."
---
Async-first: I/O paths are `async def`; never block the event loop (no `time.sleep`, no sync HTTP or DB drivers in async code).
